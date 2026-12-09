"""Tests for the generic file output agents (test_plan, tests, docs)."""

import json
import tempfile
from pathlib import Path

import pytest

from orchestrator.agents.generic import (
    DocsAgent,
    FileOutput,
    FileOutputAgent,
    FileOutputModel,
    TestPlanAgent,
    TestsAgent,
    run_docs_agent,
    run_test_plan_agent,
    run_tests_agent,
)
from orchestrator.audit import AuditLog
from orchestrator.context import RunContext
from orchestrator.llm.fake import FakeClient
from orchestrator.models import NodeSpec
from orchestrator.state import RunState as RunStateModel
from orchestrator.workspace import PolicyError, Workspace


def _make_context(workdir: Path, llm: FakeClient, node_id: str = "test") -> RunContext:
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
    spec = NodeSpec(id=node_id, depends_on=[], max_retries=2)

    return RunContext(
        run_id=run_id,
        workdir=workdir,
        state=state,
        spec=spec,
        audit=audit,
        workspace=workspace,
        llm=llm,
    )


def _write_design_inputs(workdir: Path):
    """Write design.json and design/openapi.yaml for testing."""
    design = {
        "tasks": [
            {"id": "task-1", "title": "Create Link model", "depends_on": []},
            {"id": "task-2", "title": "Create LinkRepository", "depends_on": ["task-1"]},
        ]
    }
    (workdir / "design.json").write_text(json.dumps(design, indent=2))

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
    (workdir / "design").mkdir(parents=True, exist_ok=True)
    (workdir / "design" / "openapi.yaml").write_text(openapi_yaml)


def _write_test_inputs(workdir: Path):
    """Write test-plan.md and src/main/java files for testing."""
    test_plan = """# Test Plan

## Strategy
Unit, integration, contract tests.

## Test Cases
- POST /shorten
- GET /{code}
- GET /stats/{code}
"""
    (workdir / "test-plan.md").write_text(test_plan)

    # Create src/main/java structure
    src_dir = workdir / "src" / "main" / "java" / "com" / "example" / "urlshortener"
    src_dir.mkdir(parents=True)

    (src_dir / "LinkController.java").write_text(
        "package com.example.urlshortener;\n\n"
        "import org.springframework.web.bind.annotation.*;\n\n"
        "@RestController\n"
        "class LinkController {\n"
        '    @PostMapping("/shorten")\n'
        '    String shorten() { return "short"; }\n'
        "}"
    )
    (src_dir / "LinkService.java").write_text(
        "package com.example.urlshortener;\n\n"
        "import org.springframework.stereotype.Service;\n\n"
        "@Service\n"
        "class LinkService {\n"
        '    String createShortLink(String url) { return "short"; }\n'
        "}"
    )


class TestTestPlanAgent:
    """Tests for the test_plan agent."""

    @pytest.mark.asyncio
    async def test_test_plan_agent_writes_test_plan_md(self):
        """Test plan agent should write test-plan.md."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)
            _write_design_inputs(workdir)

            fake_output = json.dumps(
                {
                    "files": [
                        {
                            "path": "test-plan.md",
                            "content": (
                                "# Test Plan\n\n## Strategy\nUnit, integration, "
                                "contract tests.\n\n## Test Cases\n- POST /shorten\n- "
                                "GET /{code}\n- GET /stats/{code}\n"
                            ),
                        }
                    ]
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "test_plan")
            result = await run_test_plan_agent(ctx)

            assert result is not None
            assert len(result.artifacts) == 1
            assert result.artifacts[0].path == "test-plan.md"

            output_path = workdir / "test-plan.md"
            assert output_path.exists()
            content = output_path.read_text()
            assert "# Test Plan" in content
            assert "POST /shorten" in content

    @pytest.mark.asyncio
    async def test_test_plan_agent_path_traversal_raises(self):
        """Test plan agent should raise PolicyError for path traversal."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)
            _write_design_inputs(workdir)

            fake_output = json.dumps(
                {
                    "files": [
                        {"path": "../evil", "content": "malicious content"},
                    ]
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "test_plan")
            agent = TestPlanAgent(llm)
            agent.build_user_prompt(ctx)

            with pytest.raises(PolicyError):
                await agent.run(ctx)

    @pytest.mark.asyncio
    async def test_test_plan_agent_secret_in_content_raises(self):
        """Test plan agent should raise PolicyError for secret in content."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)
            _write_design_inputs(workdir)

            fake_output = json.dumps(
                {
                    "files": [
                        {
                            "path": "test-plan.md",
                            "content": "api_key = sk-ant-abcdef1234567890",
                        }
                    ]
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "test_plan")
            agent = TestPlanAgent(llm)

            with pytest.raises(PolicyError):
                await agent.run(ctx)

    @pytest.mark.asyncio
    async def test_test_plan_agent_multiple_files(self):
        """Test plan agent can write multiple files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)
            _write_design_inputs(workdir)

            fake_output = json.dumps(
                {
                    "files": [
                        {"path": "test-plan.md", "content": "# Test Plan\n"},
                        {"path": "test-strategy.md", "content": "# Strategy\n"},
                    ]
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "test_plan")
            result = await run_test_plan_agent(ctx)

            assert len(result.artifacts) == 2
            artifact_paths = {a.path for a in result.artifacts}
            assert "test-plan.md" in artifact_paths
            assert "test-strategy.md" in artifact_paths


class TestTestsAgent:
    """Tests for the tests agent."""

    @pytest.mark.asyncio
    async def test_tests_agent_writes_java_test_files(self):
        """Tests agent should write test files under src/test/java/."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)
            _write_design_inputs(workdir)
            _write_test_inputs(workdir)

            test_content = (
                "package com.example.urlshortener;\n\n"
                "import org.junit.jupiter.api.Test;\n"
                "import static org.junit.jupiter.api.Assertions.*;\n\n"
                "class LinkControllerTest {\n\n"
                "    @Test\n"
                "    void testShorten() {\n"
                "        assertTrue(true);\n"
                "    }\n"
                "}\n"
            )
            fake_output = json.dumps(
                {
                    "files": [
                        {
                            "path": "com/example/urlshortener/LinkControllerTest.java",
                            "content": test_content,
                        }
                    ]
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "tests")
            result = await run_tests_agent(ctx)

            assert result is not None
            assert len(result.artifacts) == 1
            # Path should be prefixed with output_dir
            expected_path = "src/test/java/com/example/urlshortener/LinkControllerTest.java"
            assert result.artifacts[0].path == expected_path

            output_path = workdir / expected_path
            assert output_path.exists()
            content = output_path.read_text()
            assert "LinkControllerTest" in content
            assert "@Test" in content

    @pytest.mark.asyncio
    async def test_tests_agent_multiple_test_files(self):
        """Tests agent can write multiple test files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)
            _write_design_inputs(workdir)
            _write_test_inputs(workdir)

            fake_output = json.dumps(
                {
                    "files": [
                        {
                            "path": "com/example/urlshortener/LinkControllerTest.java",
                            "content": "Controller test",
                        },
                        {
                            "path": "com/example/urlshortener/LinkServiceTest.java",
                            "content": "Service test",
                        },
                        {
                            "path": "com/example/urlshortener/LinkRepositoryTest.java",
                            "content": "Repository test",
                        },
                    ]
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "tests")
            result = await run_tests_agent(ctx)

            assert len(result.artifacts) == 3
            artifact_paths = {a.path for a in result.artifacts}
            base = "src/test/java/com/example/urlshortener"
            assert f"{base}/LinkControllerTest.java" in artifact_paths
            assert f"{base}/LinkServiceTest.java" in artifact_paths
            assert f"{base}/LinkRepositoryTest.java" in artifact_paths

    @pytest.mark.asyncio
    async def test_tests_agent_includes_test_plan_and_src_in_prompt(self):
        """Tests agent prompt should include test-plan.md and src/main/java files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)
            _write_design_inputs(workdir)
            _write_test_inputs(workdir)

            fake_output = json.dumps({"files": []})
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "tests")
            agent = TestsAgent(llm)
            user_prompt = agent.build_user_prompt(ctx)

            # Check that test-plan is included
            assert "Test Plan" in user_prompt
            assert "POST /shorten" in user_prompt
            # Check that src/main/java files are included
            assert "LinkController" in user_prompt
            assert "LinkService" in user_prompt

    @pytest.mark.asyncio
    async def test_tests_agent_path_traversal_raises(self):
        """Tests agent should raise PolicyError for path traversal."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)
            _write_design_inputs(workdir)
            _write_test_inputs(workdir)

            fake_output = json.dumps(
                {
                    "files": [
                        {"path": "../../../evil", "content": "malicious content"},
                    ]
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "tests")
            agent = TestsAgent(llm)
            agent.build_user_prompt(ctx)

            with pytest.raises(PolicyError):
                await agent.run(ctx)


class TestDocsAgent:
    """Tests for the docs agent."""

    @pytest.mark.asyncio
    async def test_docs_agent_writes_docs_files(self):
        """Docs agent should write files under docs/."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)
            _write_design_inputs(workdir)

            fake_output = json.dumps(
                {
                    "files": [
                        {
                            "path": "API.md",
                            "content": "# API Documentation\n\n## Endpoints\n- POST /shorten\n",
                        },
                        {
                            "path": "README.md",
                            "content": "# Project README\n\nQuick start guide.\n",
                        },
                    ]
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "docs")
            result = await run_docs_agent(ctx)

            assert result is not None
            assert len(result.artifacts) == 2
            artifact_paths = {a.path for a in result.artifacts}
            assert "docs/API.md" in artifact_paths
            assert "docs/README.md" in artifact_paths

            api_content = (workdir / "docs/API.md").read_text()
            assert "API Documentation" in api_content

            readme_content = (workdir / "docs/README.md").read_text()
            assert "Project README" in readme_content

    @pytest.mark.asyncio
    async def test_docs_agent_path_traversal_raises(self):
        """Docs agent should raise PolicyError for path traversal."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)
            _write_design_inputs(workdir)

            fake_output = json.dumps(
                {
                    "files": [
                        {"path": "../../evil", "content": "malicious content"},
                    ]
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "docs")
            agent = DocsAgent(llm)
            agent.build_user_prompt(ctx)

            with pytest.raises(PolicyError):
                await agent.run(ctx)


class TestFileOutputModel:
    """Tests for the FileOutput and FileOutputModel models."""

    def test_file_output_model_validation(self):
        """FileOutput model should validate correctly."""
        data = {"path": "test.md", "content": "Hello world"}
        output = FileOutput(**data)
        assert output.path == "test.md"
        assert output.content == "Hello world"

    def test_file_output_model_multiple_files(self):
        """FileOutputModel should handle multiple files."""
        data = {
            "files": [
                {"path": "test1.md", "content": "Content 1"},
                {"path": "test2.md", "content": "Content 2"},
            ]
        }
        output = FileOutputModel(**data)
        assert len(output.files) == 2
        assert output.files[0].path == "test1.md"
        assert output.files[1].path == "test2.md"

    def test_file_output_model_empty(self):
        """FileOutputModel defaults to empty list."""
        output = FileOutputModel()
        assert output.files == []


class TestFileOutputAgentFactory:
    """Tests for the create_file_output_agent factory."""

    def test_create_test_plan_agent(self):
        """Factory creates test_plan agent with correct config."""
        agent = TestPlanAgent()
        assert agent.name == "test_plan"
        assert agent.prompt_file == "test_plan.v1.md"
        assert agent._inputs == ["design", "openapi"]
        assert agent._output_dir == "."

    def test_create_tests_agent(self):
        """Factory creates tests agent with correct config."""
        agent = TestsAgent()
        assert agent.name == "tests"
        assert agent.prompt_file == "tests.v1.md"
        assert agent._inputs == ["design", "openapi", "test-plan", "src/main/java"]
        assert agent._output_dir == "src/test/java"

    def test_create_docs_agent(self):
        """Factory creates docs agent with correct config."""
        agent = DocsAgent()
        assert agent.name == "docs"
        assert agent.prompt_file == "docs.v1.md"
        assert agent._inputs == ["design", "openapi"]
        assert agent._output_dir == "docs"


class TestFileOutputAgentBuildUserPrompt:
    """Tests for the build_user_prompt method."""

    @pytest.mark.asyncio
    async def test_build_user_prompt_includes_all_inputs(self):
        """User prompt should include all input artifacts."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)
            _write_design_inputs(workdir)

            fake_output = json.dumps({"files": []})
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "test")
            agent = FileOutputAgent(
                name="test",
                prompt_file="test_plan.v1.md",
                inputs=["design", "openapi"],
                output_dir=".",
                llm=llm,
            )

            user_prompt = agent.build_user_prompt(ctx)

            assert "Design" in user_prompt
            assert "Openapi" in user_prompt
            assert "URL Shortener API" in user_prompt
            assert "task-1" in user_prompt

    @pytest.mark.asyncio
    async def test_build_user_prompt_missing_input_raises(self):
        """Missing input artifact should raise FileNotFoundError."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)
            # Don't write design inputs

            fake_output = json.dumps({"files": []})
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "test")
            agent = FileOutputAgent(
                name="test",
                prompt_file="test_plan.v1.md",
                inputs=["design", "openapi"],
                output_dir=".",
                llm=llm,
            )

            with pytest.raises(FileNotFoundError):
                agent.build_user_prompt(ctx)


def test_tests_agent_uses_sonnet_model():
    """TestsAgent should use claude-sonnet-5-5 model."""
    from orchestrator.agents.generic import TestsAgent

    agent = TestsAgent()
    assert agent.model == "claude-sonnet-5-5"


def test_test_plan_agent_uses_haiku_model():
    """TestPlanAgent should use claude-haiku-5-5 model."""
    from orchestrator.agents.generic import TestPlanAgent

    agent = TestPlanAgent()
    assert agent.model == "claude-haiku-5-5"


def test_docs_agent_uses_haiku_model():
    """DocsAgent should use claude-haiku-5-5 model."""
    from orchestrator.agents.generic import DocsAgent

    agent = DocsAgent()
    assert agent.model == "claude-haiku-5-5"
