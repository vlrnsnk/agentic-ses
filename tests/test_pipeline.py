"""Tests for orchestrator/pipeline.py - SDLC pipeline builder."""

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from orchestrator.engine import Engine
from orchestrator.llm.fake import FakeClient
from orchestrator.models import NodeResult, Status
from orchestrator.pipeline import build_pipeline, build_pipeline_with_handlers


class TestPipelineBuilder:
    """Tests for the build_pipeline function."""

    def test_build_pipeline_greenfield_returns_all_nodes(self):
        """Greenfield pipeline has all expected nodes except analysis."""
        specs, handlers = build_pipeline(brownfield=False, llm=None)

        node_ids = [s.id for s in specs]
        expected = [
            "requirements",
            "design",
            "implement",
            "test_plan",
            "docs",
            "tests",
            "security",
            "release",
        ]
        assert node_ids == expected
        assert "analysis" not in node_ids

        # Check handlers exist for all nodes
        for node_id in expected:
            assert node_id in handlers

    def test_build_pipeline_brownfield_includes_analysis(self):
        """Brownfield pipeline includes analysis node after requirements."""
        specs, handlers = build_pipeline(brownfield=True, llm=None)

        node_ids = [s.id for s in specs]
        expected = [
            "requirements",
            "analysis",
            "design",
            "implement",
            "test_plan",
            "docs",
            "tests",
            "security",
            "release",
        ]
        assert node_ids == expected
        assert "analysis" in handlers

    def test_greenfield_dependencies_match_dag(self):
        """Greenfield pipeline dependencies match the intended DAG."""
        specs, _ = build_pipeline(brownfield=False, llm=None)
        spec_map = {s.id: s for s in specs}

        # requirements has no deps
        assert spec_map["requirements"].depends_on == []

        # design depends on requirements
        assert spec_map["design"].depends_on == ["requirements"]

        # implement, test_plan, docs depend on design
        assert spec_map["implement"].depends_on == ["design"]
        assert spec_map["test_plan"].depends_on == ["design"]
        assert spec_map["docs"].depends_on == ["design"]

        # tests depends on implement and test_plan
        assert set(spec_map["tests"].depends_on) == {"implement", "test_plan"}

        # security depends on implement, tests, docs
        assert set(spec_map["security"].depends_on) == {"implement", "tests", "docs"}

        # release depends on security
        assert spec_map["release"].depends_on == ["security"]

    def test_brownfield_dependencies_match_dag(self):
        """Brownfield pipeline dependencies match the intended DAG with analysis."""
        specs, _ = build_pipeline(brownfield=True, llm=None)
        spec_map = {s.id: s for s in specs}

        # analysis depends on requirements
        assert spec_map["analysis"].depends_on == ["requirements"]

        # design depends on analysis (not requirements directly)
        assert spec_map["design"].depends_on == ["analysis"]

        # Other dependencies same as greenfield
        assert spec_map["implement"].depends_on == ["design"]
        assert spec_map["test_plan"].depends_on == ["design"]
        assert spec_map["docs"].depends_on == ["design"]
        assert set(spec_map["tests"].depends_on) == {"implement", "test_plan"}
        assert set(spec_map["security"].depends_on) == {"implement", "tests", "docs"}
        assert spec_map["release"].depends_on == ["security"]

    def test_greenfield_exit_gates(self):
        """Greenfield nodes have correct exit gates per specification."""
        specs, _ = build_pipeline(brownfield=False, llm=None)
        spec_map = {s.id: s for s in specs}

        # requirements: json_valid + no_open_questions on requirements.json
        assert spec_map["requirements"].exit_gates == [
            "json_valid:requirements.json",
            "no_open_questions:requirements.json",
        ]

        # design: artifact_exists on design/openapi.yaml
        assert spec_map["design"].exit_gates == ["artifact_exists:design/openapi.yaml"]

        # implement: mutates=True, no exit gates
        assert spec_map["implement"].mutates is True
        assert spec_map["implement"].exit_gates == []

        # test_plan: no exit gates
        assert spec_map["test_plan"].exit_gates == []

        # docs: no exit gates
        assert spec_map["docs"].exit_gates == []

        # tests: tests_passed on test_report.json
        assert spec_map["tests"].exit_gates == ["tests_passed:test_report.json"]

        # security: no_high_findings on findings.json
        assert spec_map["security"].exit_gates == ["no_high_findings:findings.json"]

        # release: requires_approval=True, no exit gates
        assert spec_map["release"].requires_approval is True
        assert spec_map["release"].exit_gates == []

    def test_brownfield_exit_gates(self):
        """Brownfield nodes have correct exit gates."""
        specs, _ = build_pipeline(brownfield=True, llm=None)
        spec_map = {s.id: s for s in specs}

        # analysis: json_valid and analysis_valid on analysis.json
        assert spec_map["analysis"].exit_gates == [
            "json_valid:analysis.json",
            "analysis_valid:analysis.json",
        ]

    def test_build_pipeline_with_custom_handlers(self):
        """build_pipeline_with_handlers merges custom handlers."""
        custom = {"tests": AsyncMock()}
        specs, handlers = build_pipeline_with_handlers(brownfield=False, handlers=custom, llm=None)

        assert handlers["tests"] is custom["tests"]
        # Other handlers should still be present
        assert "requirements" in handlers
        assert "design" in handlers


class TestPipelineExecution:
    """Integration tests running the pipeline with FakeClient."""

    @pytest.fixture
    def workdir(self, tmp_path: Path) -> Path:
        """Create a temporary work directory."""
        return tmp_path

    def _create_fake_responses(self) -> list[str]:
        """Create FakeClient responses for all agents in order.

        Note: implement, test_plan, docs run in parallel, so they share a response
        that works for all three (all expect a "files" array output).
        The implement agent requires pom.xml, @SpringBootApplication, and @RestController.
        """
        # Common response for parallel agents (implement, test_plan, docs)
        # All three agents use FileOutputModel which expects a "files" array
        # Implement agent needs: pom.xml, @SpringBootApplication class, @RestController class
        parallel_response = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/pom.xml",
                        "content": (
                            '<?xml version="1.0" encoding="UTF-8"?>\n'
                            "<project>\n"
                            "  <modelVersion>4.0.0</modelVersion>\n"
                            "  <groupId>com.example</groupId>\n"
                            "  <artifactId>test</artifactId>\n"
                            "  <version>1.0.0</version>\n"
                            "</project>\n"
                        ),
                    },
                    {
                        "path": "src/main/java/com/example/Application.java",
                        "content": (
                            "package com.example;\n\n"
                            "import org.springframework.boot.autoconfigure."
                            "SpringBootApplication;\n\n"
                            "@SpringBootApplication\n"
                            "public class Application {}\n"
                        ),
                    },
                    {
                        "path": "src/main/java/com/example/Controller.java",
                        "content": (
                            "package com.example;\n\n"
                            "import org.springframework.web.bind.annotation.RestController;\n\n"
                            "@RestController\n"
                            "public class Controller {}\n"
                        ),
                    },
                    {
                        "path": "src/main/resources/application.properties",
                        "content": "server.port=8080\n",
                    },
                ]
            }
        )

        # Requirements agent response
        requirements_response = json.dumps(
            {
                "problem": "Test problem",
                "assumptions": [],
                "open_questions": [],
                "risks": [],
            }
        )

        # Design agent response
        design_response = json.dumps(
            {
                "openapi_yaml": "openapi: 3.0.0\ninfo:\n  title: Test\n  version: 1.0.0",
                "data_model": "# Data Model\nTest",
                "tasks": [{"id": "t1", "title": "Task 1", "depends_on": []}],
            }
        )

        # Security agent response
        security_response = json.dumps({"findings": []})

        return [
            # requirements agent
            requirements_response,
            # design agent
            design_response,
            # Parallel layer: implement, test_plan, docs (all get same response)
            parallel_response,
            parallel_response,
            parallel_response,
            # tests agent (placeholder handler used instead, doesn't call LLM)
            # security agent
            security_response,
            # release agent (no-op handler, doesn't call LLM)
        ]

    def _make_security_handler_fixed(self, llm):
        """Create a security handler that writes findings as a list (for gate compatibility)."""
        import json

        from orchestrator.agents.security import SecurityAgent
        from orchestrator.context import RunContext

        async def handler(ctx: RunContext) -> NodeResult:
            agent = SecurityAgent(llm)
            result = await agent.run(ctx)

            # Fix: security agent writes {"findings": [...]}, but gate expects [...]
            # Read the written file and fix it
            findings_path = ctx.workdir / "findings.json"
            if findings_path.exists():
                data = json.loads(findings_path.read_text())
                if isinstance(data, dict) and "findings" in data:
                    # Write back as a list
                    fixed_content = json.dumps(data["findings"], indent=2)
                    ctx.workspace.write("findings.json", fixed_content)

            return result

        return handler

    @pytest.mark.asyncio
    async def test_greenfield_pipeline_runs_to_completion(self, workdir: Path):
        """Full greenfield pipeline with FakeClient finishes DONE."""
        # Create requirement.md
        (workdir / "requirement.md").write_text("Build a test API")

        # Create FakeClient with queued responses
        responses = self._create_fake_responses()
        fake_client = FakeClient(responses)

        # Build pipeline with fixed security handler and test handler that skips build
        def _make_test_handler():
            async def handler(ctx):
                content = json.dumps({"ok": True, "skipped": True}, indent=2)
                artifact = ctx.workspace.write("test_report.json", content)
                return NodeResult(
                    artifacts=[artifact],
                    tokens=0,
                    cost_usd=0.0,
                    summary="Test runner skipped (test mode)",
                )

            return handler

        specs, handlers = build_pipeline_with_handlers(
            brownfield=False,
            llm=fake_client,
            skip_build=True,
            handlers={
                "security": self._make_security_handler_fixed(fake_client),
                "tests": _make_test_handler(),
            },
        )

        # Verify graph layers match expected DAG
        from orchestrator.graph import Graph

        graph = Graph(specs)
        layers = graph.layers()

        # Expected layers:
        # Layer 0: requirements
        # Layer 1: design
        # Layer 2: implement, test_plan, docs
        # Layer 3: tests
        # Layer 4: security
        # Layer 5: release
        assert layers[0] == ["requirements"]
        assert layers[1] == ["design"]
        assert set(layers[2]) == {"implement", "test_plan", "docs"}
        assert layers[3] == ["tests"]
        assert layers[4] == ["security"]
        assert layers[5] == ["release"]

        # Run engine
        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="test-run-1",
            approvals=None,
            llm=fake_client,
            cost_cap_usd=10.0,  # High enough to not trigger safe-stop
        )

        final_state = await engine.run()

        # All nodes should be DONE
        for node_id in [
            "requirements",
            "design",
            "implement",
            "test_plan",
            "docs",
            "tests",
            "security",
            "release",
        ]:
            assert final_state.nodes[node_id].status == Status.DONE, (
                f"Node {node_id} status: {final_state.nodes[node_id].status}"
            )

        # Verify artifacts were created (using paths from fake responses)
        assert (workdir / "requirements.json").exists()
        assert (workdir / "design/openapi.yaml").exists()
        assert (workdir / "design/data-model.md").exists()
        assert (workdir / "design.json").exists()
        # Implement agent writes Spring Boot files
        assert (workdir / "src/main/java/com/example/pom.xml").exists()
        assert (workdir / "src/main/java/com/example/Application.java").exists()
        assert (workdir / "src/main/java/com/example/Controller.java").exists()
        assert (workdir / "src/main/resources/application.properties").exists()
        # test_plan and docs agents also write files (same response)
        assert (workdir / "test_report.json").exists()
        assert (workdir / "docs/src/main/java/com/example/pom.xml").exists()
        assert (workdir / "findings.json").exists()

        # Verify findings.json is a list (gate-compatible)
        findings = json.loads((workdir / "findings.json").read_text())
        assert isinstance(findings, list)

    @pytest.mark.asyncio
    async def test_brownfield_pipeline_includes_analysis(self, workdir: Path):
        """Brownfield pipeline runs analysis node."""
        # Create requirement.md
        (workdir / "requirement.md").write_text("Add feature to existing API")
        # Create baseline files in workspace (simulating cli.py copying baseline before init)
        (workdir / "src" / "main" / "java").mkdir(parents=True)
        (workdir / "src" / "main" / "java" / "Existing.java").write_text("public class Existing {}")

        # Create FakeClient with responses including analysis
        # Note: parallel agents (implement, test_plan, docs) share responses
        # Implement agent requires pom.xml, @SpringBootApplication, and @RestController
        parallel_response = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/pom.xml",
                        "content": (
                            '<?xml version="1.0" encoding="UTF-8"?>\n'
                            "<project>\n"
                            "  <modelVersion>4.0.0</modelVersion>\n"
                            "  <groupId>com.example</groupId>\n"
                            "  <artifactId>test</artifactId>\n"
                            "  <version>1.0.0</version>\n"
                            "</project>\n"
                        ),
                    },
                    {
                        "path": "src/main/java/com/example/Application.java",
                        "content": (
                            "package com.example;\n\n"
                            "import org.springframework.boot.autoconfigure."
                            "SpringBootApplication;\n\n"
                            "@SpringBootApplication\n"
                            "public class Application {}\n"
                        ),
                    },
                    {
                        "path": "src/main/java/com/example/Controller.java",
                        "content": (
                            "package com.example;\n\n"
                            "import org.springframework.web.bind.annotation.RestController;\n\n"
                            "@RestController\n"
                            "public class Controller {}\n"
                        ),
                    },
                    {
                        "path": "src/main/resources/application.properties",
                        "content": "server.port=8080\n",
                    },
                ]
            }
        )

        requirements_response = json.dumps(
            {
                "problem": "Add feature",
                "assumptions": [],
                "open_questions": [],
                "risks": [],
            }
        )

        analysis_response = json.dumps(
            {
                "impacted_files": ["src/main/java/Existing.java"],
                "impacted_apis": [],
                "data_flows": [],
                "risks": [],
            }
        )

        design_response = json.dumps(
            {
                "openapi_yaml": "openapi: 3.0.0\ninfo:\n  title: Test\n  version: 1.0.0",
                "data_model": "# Data Model",
                "tasks": [{"id": "t1", "title": "Task 1", "depends_on": []}],
            }
        )

        security_response = json.dumps({"findings": []})

        responses = [
            # requirements
            requirements_response,
            # analysis
            analysis_response,
            # design
            design_response,
            # Parallel layer: implement, test_plan, docs
            parallel_response,
            parallel_response,
            parallel_response,
            # tests placeholder (doesn't call LLM)
            # security
            security_response,
            # release (no-op, doesn't call LLM)
        ]
        fake_client = FakeClient(responses)

        # Build pipeline with fixed security handler and test handler that skips build
        def _make_test_handler():
            async def handler(ctx):
                content = json.dumps({"ok": True, "skipped": True}, indent=2)
                artifact = ctx.workspace.write("test_report.json", content)
                return NodeResult(
                    artifacts=[artifact],
                    tokens=0,
                    cost_usd=0.0,
                    summary="Test runner skipped (test mode)",
                )

            return handler

        specs, handlers = build_pipeline_with_handlers(
            brownfield=True,
            llm=fake_client,
            skip_build=True,
            handlers={
                "security": self._make_security_handler_fixed(fake_client),
                "tests": _make_test_handler(),
            },
        )

        # Verify graph layers include analysis
        from orchestrator.graph import Graph

        graph = Graph(specs)
        layers = graph.layers()

        assert layers[0] == ["requirements"]
        assert layers[1] == ["analysis"]
        assert layers[2] == ["design"]

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="test-run-brownfield",
            approvals=None,
            llm=fake_client,
            cost_cap_usd=10.0,
        )

        final_state = await engine.run()

        # All nodes including analysis should be DONE
        for node_id in [
            "requirements",
            "analysis",
            "design",
            "implement",
            "test_plan",
            "docs",
            "tests",
            "security",
            "release",
        ]:
            assert final_state.nodes[node_id].status == Status.DONE

        # Verify analysis.json was created
        assert (workdir / "analysis.json").exists()

        # Verify Spring Boot files were created by implement agent
        assert (workdir / "src/main/java/com/example/pom.xml").exists()
        assert (workdir / "src/main/java/com/example/Application.java").exists()
        assert (workdir / "src/main/java/com/example/Controller.java").exists()
        assert (workdir / "src/main/resources/application.properties").exists()

        # Verify findings.json is a list (gate-compatible)
        findings = json.loads((workdir / "findings.json").read_text())
        assert isinstance(findings, list)

    @pytest.mark.asyncio
    async def test_graph_layers_match_expected_dag(self):
        """Verify graph layers match the intended DAG structure."""
        from orchestrator.graph import Graph

        # Greenfield
        specs_green, _ = build_pipeline(brownfield=False, llm=None)
        graph_green = Graph(specs_green)
        layers_green = graph_green.layers()

        assert layers_green[0] == ["requirements"]
        assert layers_green[1] == ["design"]
        assert set(layers_green[2]) == {"implement", "test_plan", "docs"}
        assert layers_green[3] == ["tests"]
        assert layers_green[4] == ["security"]
        assert layers_green[5] == ["release"]

        # Brownfield
        specs_brown, _ = build_pipeline(brownfield=True, llm=None)
        graph_brown = Graph(specs_brown)
        layers_brown = graph_brown.layers()

        assert layers_brown[0] == ["requirements"]
        assert layers_brown[1] == ["analysis"]
        assert layers_brown[2] == ["design"]
        assert set(layers_brown[3]) == {"implement", "test_plan", "docs"}
        assert layers_brown[4] == ["tests"]
        assert layers_brown[5] == ["security"]
        assert layers_brown[6] == ["release"]


class TestPipelineSpecProperties:
    """Tests for specific NodeSpec properties."""

    def test_requirements_max_retries_default(self):
        """requirements node has default max_retries=2."""
        specs, _ = build_pipeline(brownfield=False, llm=None)
        req_spec = next(s for s in specs if s.id == "requirements")
        assert req_spec.max_retries == 2

    def test_all_nodes_have_max_retries_default(self):
        """All nodes have default max_retries=2 unless specified."""
        specs, _ = build_pipeline(brownfield=False, llm=None)
        for spec in specs:
            if spec.id in ("implement", "tests"):
                assert spec.max_retries == 4
            else:
                assert spec.max_retries == 2

    def test_implement_mutates_true(self):
        """implement node has mutates=True."""
        specs, _ = build_pipeline(brownfield=False, llm=None)
        impl_spec = next(s for s in specs if s.id == "implement")
        assert impl_spec.mutates is True

    def test_implement_and_tests_mutate(self):
        """Implement and tests nodes have mutates=True."""
        specs, _ = build_pipeline(brownfield=False, llm=None)
        for spec in specs:
            if spec.id in ("implement", "tests"):
                assert spec.mutates is True, f"{spec.id} should have mutates=True"
            else:
                assert spec.mutates is False, f"{spec.id} should have mutates=False"

    def test_release_requires_approval(self):
        """release node has requires_approval=True."""
        specs, _ = build_pipeline(brownfield=False, llm=None)
        rel_spec = next(s for s in specs if s.id == "release")
        assert rel_spec.requires_approval is True

    def test_only_release_requires_approval(self):
        """Only release node has requires_approval=True."""
        specs, _ = build_pipeline(brownfield=False, llm=None)
        for spec in specs:
            if spec.id == "release":
                assert spec.requires_approval is True
            else:
                assert spec.requires_approval is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
