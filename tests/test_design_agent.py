"""Tests for the design agent."""

import json
import tempfile
from pathlib import Path

import pytest

from orchestrator.agents.design import DesignAgent, DesignOutput, run_design_agent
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
    spec = NodeSpec(id="design", depends_on=["requirements"], max_retries=2)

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
async def test_design_agent_writes_three_files():
    """Design agent should write openapi.yaml, data-model.md, and design.json."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)

        # Write requirements.json (output from requirements agent)
        requirements = {
            "problem": (
                "Build a URL shortener REST API with create, redirect, and analytics endpoints"
            ),
            "assumptions": [
                "In-memory storage is sufficient for this scope",
                "No authentication required",
            ],
            "open_questions": [],
            "risks": [
                "In-memory storage loses data on restart",
                "No rate limiting may allow abuse",
            ],
        }
        (workdir / "requirements.json").write_text(json.dumps(requirements, indent=2))

        # FakeClient returns valid design output
        openapi_yaml = """openapi: 3.1.0
info:
  title: URL Shortener API
  version: 1.0.0
paths:
  /shorten:
    post:
      summary: Create a short link
      responses:
        '201':
          description: Short link created
  /{code}:
    get:
      summary: Redirect to original URL
      responses:
        '302':
          description: Redirect
  /stats/{code}:
    get:
      summary: Get click analytics
      responses:
        '200':
          description: Analytics data
"""
        data_model = """# Data Model

## Link
- id: string (short code)
- url: string (original URL)
- clicks: integer (click count)
- created_at: datetime
"""
        tasks = [
            {"id": "task-1", "title": "Create Link model", "depends_on": []},
            {"id": "task-2", "title": "Create LinkRepository", "depends_on": ["task-1"]},
            {"id": "task-3", "title": "Create LinkService", "depends_on": ["task-2"]},
            {"id": "task-4", "title": "Create LinkController", "depends_on": ["task-3"]},
            {"id": "task-5", "title": "Configure Spring Boot application", "depends_on": []},
        ]
        fake_output = json.dumps(
            {
                "openapi_yaml": openapi_yaml,
                "data_model": data_model,
                "tasks": tasks,
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)
        result = await run_design_agent(ctx)

        # Check result
        assert result is not None
        assert len(result.artifacts) == 3

        # Verify the three files exist
        artifact_paths = {a.path for a in result.artifacts}
        assert "design/openapi.yaml" in artifact_paths
        assert "design/data-model.md" in artifact_paths
        assert "design.json" in artifact_paths

        # Verify file contents
        openapi_content = (workdir / "design/openapi.yaml").read_text()
        assert "openapi: 3.1.0" in openapi_content
        assert "URL Shortener API" in openapi_content

        data_model_content = (workdir / "design/data-model.md").read_text()
        assert "# Data Model" in data_model_content
        assert "Link" in data_model_content

        design_json_content = (workdir / "design.json").read_text()
        design_data = json.loads(design_json_content)
        assert "tasks" in design_data
        assert len(design_data["tasks"]) == 5
        assert design_data["tasks"][0]["id"] == "task-1"
        assert design_data["tasks"][0]["depends_on"] == []
        assert design_data["tasks"][1]["depends_on"] == ["task-1"]


@pytest.mark.asyncio
async def test_design_agent_with_analysis():
    """Design agent should include analysis.json in prompt when present."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)

        # Write requirements.json
        requirements = {
            "problem": "Add link expiry and rate limiting",
            "assumptions": ["Existing URL shortener exists"],
            "open_questions": [],
            "risks": ["Breaking changes to API"],
        }
        (workdir / "requirements.json").write_text(json.dumps(requirements, indent=2))

        # Write analysis.json (brownfield scenario)
        analysis = {
            "impacted_files": ["src/main/java/com/example/LinkController.java"],
            "impacted_apis": ["POST /shorten", "GET /{code}"],
            "data_flows": ["Link creation -> storage", "Redirect -> click tracking"],
            "risks": ["Existing tests may need updates"],
        }
        (workdir / "analysis.json").write_text(json.dumps(analysis, indent=2))

        fake_output = json.dumps(
            {
                "openapi_yaml": "openapi: 3.1.0\ninfo:\n  title: Test\n  version: 1.0.0\npaths: {}",
                "data_model": (
                    "# Data Model\n\n## Link\n- id: string\n- url: string\n"
                    "- expires_at: datetime\n- ip_limit: integer"
                ),
                "tasks": [
                    {"id": "task-1", "title": "Update Link model", "depends_on": []},
                    {"id": "task-2", "title": "Update LinkController", "depends_on": ["task-1"]},
                ],
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)

        # Capture the user prompt by accessing the agent directly
        agent = DesignAgent(llm)
        user_prompt = agent.build_user_prompt(ctx)

        # Verify analysis appears in prompt
        assert "Codebase Analysis" in user_prompt
        assert "impacted_files" in user_prompt
        assert "LinkController.java" in user_prompt
        assert "impacted_apis" in user_prompt


@pytest.mark.asyncio
async def test_design_output_model_validation():
    """DesignOutput and Task models should validate correctly."""
    # Valid data
    data = {
        "openapi_yaml": "openapi: 3.1.0\ninfo:\n  title: Test\n  version: 1.0.0\npaths: {}",
        "data_model": "# Model\n\n## Entity\n- field: type",
        "tasks": [
            {"id": "task-1", "title": "Task 1", "depends_on": []},
            {"id": "task-2", "title": "Task 2", "depends_on": ["task-1"]},
        ],
    }
    output = DesignOutput(**data)
    assert output.openapi_yaml.startswith("openapi: 3.1.0")
    assert output.data_model.startswith("# Model")
    assert len(output.tasks) == 2
    assert output.tasks[0].id == "task-1"
    assert output.tasks[1].depends_on == ["task-1"]

    # Defaults
    minimal = DesignOutput(
        openapi_yaml="openapi: 3.1.0\ninfo:\n  title: Test\n  version: 1.0.0\npaths: {}",
        data_model="# Model",
    )
    assert minimal.tasks == []


@pytest.mark.asyncio
async def test_missing_requirements_file_raises():
    """Missing requirements.json should raise FileNotFoundError."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        # Don't create requirements.json

        llm = FakeClient(
            [
                json.dumps(
                    {
                        "openapi_yaml": (
                            "openapi: 3.1.0\ninfo:\n  title: Test\n  version: 1.0.0\npaths: {}"
                        ),
                        "data_model": "# Model",
                        "tasks": [],
                    }
                )
            ]
        )
        ctx = _make_context(workdir, llm)

        agent = DesignAgent(llm)
        with pytest.raises(FileNotFoundError):
            agent.build_user_prompt(ctx)


@pytest.mark.asyncio
async def test_agent_writes_artifacts_with_correct_sha256():
    """Agent should write artifacts with correct SHA256."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)

        requirements = {
            "problem": "Build a simple API",
            "assumptions": [],
            "open_questions": [],
            "risks": [],
        }
        (workdir / "requirements.json").write_text(json.dumps(requirements))

        fake_output = json.dumps(
            {
                "openapi_yaml": (
                    "openapi: 3.1.0\ninfo:\n  title: Test\n  version: 1.0.0\npaths: {}"
                ),
                "data_model": "# Model",
                "tasks": [],
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)
        result = await run_design_agent(ctx)

        # Verify artifacts
        assert len(result.artifacts) == 3
        for artifact in result.artifacts:
            assert artifact.sha256 is not None
            assert len(artifact.sha256) == 64  # SHA256 hex length

            # Verify file content matches artifact
            content = (workdir / artifact.path).read_text()
            from orchestrator.hashing import sha256_text

            assert artifact.sha256 == sha256_text(content)


@pytest.mark.asyncio
async def test_tasks_parse_as_valid_dag():
    """Tasks should form a valid DAG (no cycles in depends_on)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)

        requirements = {
            "problem": "Test",
            "assumptions": [],
            "open_questions": [],
            "risks": [],
        }
        (workdir / "requirements.json").write_text(json.dumps(requirements))

        # Valid DAG tasks
        tasks = [
            {"id": "task-1", "title": "Task 1", "depends_on": []},
            {"id": "task-2", "title": "Task 2", "depends_on": ["task-1"]},
            {"id": "task-3", "title": "Task 3", "depends_on": ["task-1"]},
            {"id": "task-4", "title": "Task 4", "depends_on": ["task-2", "task-3"]},
        ]
        fake_output = json.dumps(
            {
                "openapi_yaml": (
                    "openapi: 3.1.0\ninfo:\n  title: Test\n  version: 1.0.0\npaths: {}"
                ),
                "data_model": "# Model",
                "tasks": tasks,
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)
        await run_design_agent(ctx)

        design_json_content = (workdir / "design.json").read_text()
        design_data = json.loads(design_json_content)
        task_list = design_data["tasks"]

        # Verify DAG property: no task depends on itself directly or indirectly
        task_map = {t["id"]: t for t in task_list}

        def has_path(start: str, target: str, visited: set[str]) -> bool:
            if start == target:
                return True
            if start in visited:
                return False
            visited.add(start)
            for dep in task_map.get(start, {}).get("depends_on", []):
                if has_path(dep, target, visited):
                    return True
            return False

        # Check no cycles
        for task in task_list:
            for dep in task["depends_on"]:
                assert not has_path(dep, task["id"], set()), (
                    f"Cycle detected involving {task['id']} and {dep}"
                )

        # Check all dependencies exist
        for task in task_list:
            for dep in task["depends_on"]:
                assert dep in task_map, f"Task {task['id']} depends on non-existent {dep}"


def test_design_agent_uses_haiku_model():
    """DesignAgent should use claude-haiku-5-5 model."""
    from orchestrator.agents.design import DesignAgent

    assert DesignAgent.model == "claude-haiku-5-5"
