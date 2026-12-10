"""Tests for the implement agent."""

import json
import tempfile
from pathlib import Path

import pytest

from orchestrator.agents.implement import (
    ImplementAgent,
    ImplementAgentError,
    ImplementOutput,
    run_implement_agent,
)
from orchestrator.audit import AuditLog
from orchestrator.context import RunContext
from orchestrator.llm.fake import FakeClient
from orchestrator.models import NodeSpec
from orchestrator.state import RunState as RunStateModel
from orchestrator.workspace import Workspace


def _make_context(workdir: Path, llm: FakeClient, skip_build: bool = True) -> RunContext:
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
    spec = NodeSpec(id="implement", depends_on=["design"], max_retries=2)

    ctx = RunContext(
        run_id=run_id,
        workdir=workdir,
        state=state,
        spec=spec,
        audit=audit,
        workspace=workspace,
        llm=llm,
    )
    # Set skip_build to avoid running mvn compile in tests
    ctx.skip_build = skip_build
    return ctx


def _write_design_and_openapi(workdir: Path):
    """Helper to write design.json and openapi.yaml."""
    design = {"tasks": []}
    (workdir / "design.json").write_text(json.dumps(design))
    (workdir / "design").mkdir(parents=True, exist_ok=True)
    openapi_content = "openapi: 3.1.0\ninfo:\n  title: Test\n  version: 1.0.0\npaths: {}"
    (workdir / "design" / "openapi.yaml").write_text(openapi_content)


@pytest.mark.asyncio
async def test_implement_agent_writes_files():
    """Implement agent should write multiple files from FakeClient output."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)

        # Write design.json (output from design agent)
        design = {
            "tasks": [
                {"id": "task-1", "title": "Create Link model", "depends_on": []},
                {"id": "task-2", "title": "Create LinkRepository", "depends_on": ["task-1"]},
            ]
        }
        (workdir / "design.json").write_text(json.dumps(design, indent=2))

        # Write design/openapi.yaml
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

        # FakeClient returns files WITHOUT pom.xml (template provides it)
        app_java = """package com.example.urlshortener;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        controller_java = """package com.example.urlshortener;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/")
public class LinkController {

    @PostMapping("/shorten")
    public String shorten(@RequestBody String url) {
        return "shortened";
    }

    @GetMapping("/{code}")
    public String redirect(@PathVariable String code) {
        return "redirect";
    }
}
"""
        fake_output = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/urlshortener/Application.java",
                        "content": app_java,
                    },
                    {
                        "path": "src/main/java/com/example/urlshortener/LinkController.java",
                        "content": controller_java,
                    },
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)
        result = await run_implement_agent(ctx)

        # Check result
        assert result is not None
        # 2 LLM files + 1 template pom.xml = 3 artifacts
        assert len(result.artifacts) == 3

        # Verify the files exist
        artifact_paths = {a.path for a in result.artifacts}
        assert "pom.xml" in artifact_paths
        assert "src/main/java/com/example/urlshortener/Application.java" in artifact_paths
        assert "src/main/java/com/example/urlshortener/LinkController.java" in artifact_paths

        # Verify pom.xml content matches template (at workspace root)
        pom_content = (workdir / "pom.xml").read_text()
        assert "spring-boot-starter-parent" in pom_content
        assert "<java.version>17</java.version>" in pom_content
        assert "3.3.5" in pom_content  # Template version
        assert "spring-boot-starter-test" in pom_content  # Template has test dependency
        assert "spring-boot-maven-plugin" in pom_content  # Template has plugin

        app_path = "src/main/java/com/example/urlshortener/Application.java"
        app_content = (workdir / app_path).read_text()
        assert "@SpringBootApplication" in app_content

        controller_path = "src/main/java/com/example/urlshortener/LinkController.java"
        controller_content = (workdir / controller_path).read_text()
        assert "@RestController" in controller_content
        assert "@PostMapping" in controller_content


@pytest.mark.asyncio
async def test_implement_agent_path_traversal_raises():
    """Implement agent should raise ImplementAgentError for path traversal attempt."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)

        # Write design.json
        design = {"tasks": []}
        (workdir / "design.json").write_text(json.dumps(design))

        # Write design/openapi.yaml
        openapi_content = "openapi: 3.1.0\ninfo:\n  title: Test\n  version: 1.0.0\npaths: {}"
        (workdir / "design").mkdir(parents=True, exist_ok=True)
        (workdir / "design" / "openapi.yaml").write_text(openapi_content)

        # FakeClient returns a file with path traversal
        fake_output = json.dumps(
            {
                "files": [
                    {"path": "../evil", "content": "malicious content"},
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)

        agent = ImplementAgent(llm)
        agent.build_user_prompt(ctx)

        # Run the agent - should raise ImplementAgentError during write_outputs
        with pytest.raises(ImplementAgentError) as exc_info:
            await agent.run(ctx)

        error = exc_info.value
        assert "directory_traversal" in str(error)
        assert error.tokens > 0
        assert error.cost_usd >= 0.0
        # Check retry feedback stored on agent
        assert "Policy violation" in agent._last_rejection_error
        assert "directory_traversal" in agent._last_rejection_error


@pytest.mark.asyncio
async def test_implement_agent_secret_in_content_raises():
    """Implement agent should raise ImplementAgentError for secret in file content."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)

        # Write design.json
        design = {"tasks": []}
        (workdir / "design.json").write_text(json.dumps(design))

        # Write design/openapi.yaml
        (workdir / "design").mkdir(parents=True, exist_ok=True)
        openapi_content = "openapi: 3.1.0\ninfo:\n  title: Test\n  version: 1.0.0\npaths: {}"
        (workdir / "design" / "openapi.yaml").write_text(openapi_content)

        # FakeClient returns a file with a secret (AWS access key pattern)
        fake_output = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/resources/application.properties",
                        "content": (
                            "aws.access.key=AKIAIOSFODNN7EXAMPLE\n"
                            "spring.datasource.url=jdbc:h2:mem:test"
                        ),
                    }
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)

        agent = ImplementAgent(llm)

        # Run the agent - should raise ImplementAgentError during write_outputs
        with pytest.raises(ImplementAgentError) as exc_info:
            await agent.run(ctx)

        error = exc_info.value
        assert "aws_access_key" in str(error)
        assert error.tokens > 0
        assert error.cost_usd >= 0.0
        # Check retry feedback stored on agent
        assert "Policy violation" in agent._last_rejection_error
        assert "aws_access_key" in agent._last_rejection_error


@pytest.mark.asyncio
async def test_implement_output_model_validation():
    """ImplementOutput and FileOutput models should validate correctly."""
    # Valid data
    data = {
        "files": [
            {"path": "src/main/java/com/example/App.java", "content": "public class App {}"},
            {"path": "src/main/resources/application.properties", "content": "server.port=8080"},
        ]
    }
    output = ImplementOutput(**data)
    assert len(output.files) == 2
    assert output.files[0].path == "src/main/java/com/example/App.java"
    assert output.files[0].content == "public class App {}"
    assert output.files[1].path == "src/main/resources/application.properties"

    # Empty files list (default)
    minimal = ImplementOutput()
    assert minimal.files == []


@pytest.mark.asyncio
async def test_missing_design_file_raises():
    """Missing design.json should raise FileNotFoundError."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        # Don't create design.json

        llm = FakeClient([json.dumps({"files": []})])
        ctx = _make_context(workdir, llm)

        agent = ImplementAgent(llm)
        with pytest.raises(FileNotFoundError):
            agent.build_user_prompt(ctx)


@pytest.mark.asyncio
async def test_agent_writes_artifacts_with_correct_sha256():
    """Agent should write artifacts with correct SHA256."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)

        design = {"tasks": []}
        (workdir / "design.json").write_text(json.dumps(design))
        (workdir / "design").mkdir(parents=True, exist_ok=True)
        openapi_content = "openapi: 3.1.0\ninfo:\n  title: Test\n  version: 1.0.0\npaths: {}"
        (workdir / "design" / "openapi.yaml").write_text(openapi_content)

        fake_output = json.dumps(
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
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)
        result = await run_implement_agent(ctx)

        # Verify artifacts
        assert len(result.artifacts) == 3
        for artifact in result.artifacts:
            assert artifact.sha256 is not None
            assert len(artifact.sha256) == 64  # SHA256 hex length

            # Verify file content matches artifact
            content = (workdir / artifact.path).read_text()
            from orchestrator.hashing import sha256_text

            assert artifact.sha256 == sha256_text(content)


# New completeness validation tests


@pytest.mark.asyncio
async def test_implement_agent_complete_file_set_passes():
    """Complete Spring Boot file set with @SpringBootApplication,
    @RestController, and application.properties should pass (pom.xml from template)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        app_java = """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        controller_java = """package com.example;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class TestController {

    @GetMapping("/hello")
    public String hello() {
        return "world";
    }
}
"""
        props = """server.port=8080
spring.application.name=test-app
"""
        fake_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/Application.java", "content": app_java},
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                    {"path": "src/main/resources/application.properties", "content": props},
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)
        result = await run_implement_agent(ctx)

        assert result is not None
        # 3 LLM files + 1 template pom.xml = 4 artifacts
        assert len(result.artifacts) == 4


@pytest.mark.asyncio
async def test_implement_agent_llm_pom_xml_ignored():
    """LLM-provided pom.xml should be ignored; template pom.xml used instead."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        # LLM provides a pom.xml (different from template)
        llm_pom_xml = """<?xml version="1.0" encoding="UTF-8"?>
<project>
    <modelVersion>4.0.0</modelVersion>
    <groupId>com.example</groupId>
    <artifactId>llm-app</artifactId>
    <version>9.9.9</version>
</project>
"""
        app_java = """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        controller_java = """package com.example;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class TestController {

    @GetMapping("/hello")
    public String hello() {
        return "world";
    }
}
"""
        fake_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/pom.xml", "content": llm_pom_xml},
                    {"path": "src/main/java/com/example/Application.java", "content": app_java},
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)
        result = await run_implement_agent(ctx)

        assert result is not None
        # 2 LLM files (Application, Controller) + 1 template pom.xml = 3 artifacts
        # LLM pom.xml is ignored
        assert len(result.artifacts) == 3

        # Verify pom.xml at workspace root matches template, not LLM version
        pom_content = (workdir / "pom.xml").read_text()
        assert "3.3.5" in pom_content  # Template version
        assert "spring-boot-starter-test" in pom_content  # Template has test dependency
        assert "spring-boot-maven-plugin" in pom_content  # Template has plugin
        assert "llm-app" not in pom_content  # LLM version ignored
        assert "9.9.9" not in pom_content  # LLM version ignored

        # Check audit log has "llm pom.xml ignored" entry
        audit_content = (workdir / "audit.jsonl").read_text()
        assert "llm pom.xml ignored" in audit_content


@pytest.mark.asyncio
async def test_implement_agent_missing_spring_boot_application_raises():
    """Missing @SpringBootApplication class should raise ImplementAgentError."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        controller_java = """package com.example;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class TestController {

    @GetMapping("/hello")
    public String hello() {
        return "world";
    }
}
"""
        fake_output = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)

        with pytest.raises(ImplementAgentError) as exc_info:
            await run_implement_agent(ctx)

        error = exc_info.value
        assert "@SpringBootApplication" in str(error)
        assert error.tokens > 0
        assert error.cost_usd >= 0.0


@pytest.mark.asyncio
async def test_implement_agent_missing_rest_controller_raises():
    """Missing @RestController class should raise ImplementAgentError."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        app_java = """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        fake_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/Application.java", "content": app_java},
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)

        with pytest.raises(ImplementAgentError) as exc_info:
            await run_implement_agent(ctx)

        error = exc_info.value
        assert "@RestController" in str(error)
        assert error.tokens > 0
        assert error.cost_usd >= 0.0


# ===== Compile check tests =====


@pytest.mark.asyncio
async def test_implement_agent_skip_build_skips_compile_check():
    """When skip_build=True, compile check should be skipped."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        app_java = """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        controller_java = """package com.example;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class TestController {

    @GetMapping("/hello")
    public String hello() {
        return "world";
    }
}
"""
        fake_output = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/Application.java",
                        "content": app_java,
                    },
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )
        llm = FakeClient([fake_output])

        # Create context with skip_build=True
        ctx = _make_context(workdir, llm, skip_build=True)
        result = await run_implement_agent(ctx)

        assert result is not None
        # 2 LLM files + 1 template pom.xml = 3 artifacts
        assert len(result.artifacts) == 3


@pytest.mark.asyncio
async def test_implement_agent_mvn_missing_skips_compile_check(monkeypatch):
    """When mvn is not installed, compile check should be skipped and recorded in audit."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        # Hide mvn from PATH
        monkeypatch.delenv("PATH", raising=False)
        monkeypatch.setenv("PATH", "/usr/bin:/bin")  # Minimal PATH without mvn

        app_java = """package com.example;

import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {}
"""
        controller_java = """package com.example;

import org.springframework.web.bind.annotation.RestController;

@RestController
public class TestController {}
"""
        fake_output = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/Application.java",
                        "content": app_java,
                    },
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm, skip_build=False)
        result = await run_implement_agent(ctx)

        assert result is not None
        # 2 LLM files + 1 template pom.xml = 3 artifacts
        assert len(result.artifacts) == 3

        # Check audit has compile_skipped record
        audit_content = (workdir / "audit.jsonl").read_text()
        assert "compile_skipped: mvn not installed" in audit_content


@pytest.mark.asyncio
async def test_implement_agent_compile_failure_then_retry_succeeds(monkeypatch):
    """Compile failure on first attempt, corrected second response succeeds with error in prompt."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        # First response: incomplete code that won't compile (missing class body)
        app_java_bad = """package com.example;

import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    // Missing main method and proper structure
}
"""
        controller_java_bad = """package com.example;

import org.springframework.web.bind.annotation.RestController;

@RestController
public class TestController {
    // Missing method implementation - will cause compile error
}
"""
        bad_output = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/Application.java",
                        "content": app_java_bad,
                    },
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java_bad,
                    },
                ]
            }
        )

        # Second response: corrected code that compiles
        app_java_good = """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        controller_java_good = """package com.example;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class TestController {

    @GetMapping("/hello")
    public String hello() {
        return "world";
    }
}
"""
        good_output = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/Application.java",
                        "content": app_java_good,
                    },
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java_good,
                    },
                ]
            }
        )

        # FakeClient will return bad output first, then good output on retry
        llm = FakeClient([bad_output, good_output])

        # We need to mock the compile check to simulate failure then success
        # Since we can't easily run mvn in tests, we'll mock the _run_compile_check method
        from orchestrator.agents.implement import ImplementAgent

        original_compile_check = ImplementAgent._run_compile_check

        call_count = {"count": 0}

        async def mock_compile_check(self, workdir, audit):
            call_count["count"] += 1
            if call_count["count"] == 1:
                # First call: simulate compile failure
                error_msg = (
                    "Compilation failed:\n"
                    "[ERROR] TestController.java:10: error: missing return statement\n"
                    "[ERROR] 1 error"
                )
                raise RuntimeError(error_msg) from None
            # Second call: success (no exception)

        # Patch the method
        ImplementAgent._run_compile_check = mock_compile_check

        try:
            ctx = _make_context(workdir, llm, skip_build=False)
            # We need to set max_retries to at least 1 for retry to work
            ctx.spec.max_retries = 1

            # First run should fail with compile error
            # The engine would retry, but we're testing the agent directly
            # So we simulate: first call fails, second call (retry) succeeds

            # Actually, the agent's run() method is called once per attempt
            # The retry logic is in the engine, not in the agent
            # Let's test that the error is stored and included in the next prompt

            agent = ImplementAgent(llm, skip_build=False)

            # First attempt - should fail
            with pytest.raises(ImplementAgentError, match="Compilation failed"):
                await agent.run(ctx)

            # Check that error was stored
            assert agent._last_rejection_error is not None
            assert "Compilation failed" in agent._last_rejection_error
            assert "missing return statement" in agent._last_rejection_error

            # Second attempt - build prompt should include the error
            prompt = agent.build_user_prompt(ctx)
            assert "previous attempt failed to compile" in prompt
            assert "missing return statement" in prompt
            # Should NOT contain the generalized "file paths you returned were" for compile errors
            assert "file paths you returned were" not in prompt

            # Now run with good output (simulating retry with corrected code)
            # We need a new agent with the good output
            llm2 = FakeClient([good_output])
            agent2 = ImplementAgent(llm2, skip_build=False)
            # Manually set the last error to simulate retry
            agent2._last_rejection_error = agent._last_rejection_error

            ctx2 = _make_context(workdir, llm2, skip_build=False)
            result = await agent2.run(ctx2)

            assert result is not None
            # 2 LLM files + 1 template pom.xml = 3 artifacts
            assert len(result.artifacts) == 3

        finally:
            # Restore original method
            ImplementAgent._run_compile_check = original_compile_check


# ===== Generalized retry feedback tests =====


@pytest.mark.asyncio
async def test_implement_agent_retry_feedback_missing_spring_boot_app():
    """First response lacks @SpringBootApplication; second includes it."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        controller_java = """package com.example;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class TestController {

    @GetMapping("/hello")
    public String hello() {
        return "world";
    }
}
"""
        bad_output = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )

        app_java = """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        good_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/Application.java", "content": app_java},
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )

        llm = FakeClient([bad_output, good_output])
        agent = ImplementAgent(llm, skip_build=True)

        ctx = _make_context(workdir, llm, skip_build=True)

        # First attempt - should fail with missing @SpringBootApplication
        with pytest.raises(ImplementAgentError) as exc_info:
            await agent.run(ctx)

        error = exc_info.value
        assert "@SpringBootApplication" in str(error)
        assert error.tokens > 0
        assert error.cost_usd >= 0.0

        # Check that rejection error and file paths were stored
        assert agent._last_rejection_error is not None
        assert "@SpringBootApplication" in agent._last_rejection_error
        assert len(agent._last_file_paths) == 1
        assert "src/main/java/com/example/TestController.java" in agent._last_file_paths

        # Second attempt - build prompt should include rejection feedback
        prompt = agent.build_user_prompt(ctx)
        assert "previous attempt was rejected" in prompt
        assert "@SpringBootApplication" in prompt
        assert "src/main/java/com/example/TestController.java" in prompt


@pytest.mark.asyncio
async def test_implement_agent_retry_feedback_missing_rest_controller():
    """First response lacks @RestController; second includes it."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        app_java = """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        bad_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/Application.java", "content": app_java},
                ]
            }
        )

        controller_java = """package com.example;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class TestController {

    @GetMapping("/hello")
    public String hello() {
        return "world";
    }
}
"""
        good_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/Application.java", "content": app_java},
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )

        llm = FakeClient([bad_output, good_output])
        agent = ImplementAgent(llm, skip_build=True)

        ctx = _make_context(workdir, llm, skip_build=True)

        # First attempt - should fail with missing @RestController
        with pytest.raises(ImplementAgentError) as exc_info:
            await agent.run(ctx)

        error = exc_info.value
        assert "@RestController" in str(error)
        assert error.tokens > 0
        assert error.cost_usd >= 0.0

        # Check that rejection error and file paths were stored
        assert agent._last_rejection_error is not None
        assert "@RestController" in agent._last_rejection_error
        assert len(agent._last_file_paths) == 1
        assert "src/main/java/com/example/Application.java" in agent._last_file_paths

        # Second attempt - build prompt should include rejection feedback
        prompt = agent.build_user_prompt(ctx)
        assert "previous attempt was rejected" in prompt
        assert "@RestController" in prompt
        assert "src/main/java/com/example/Application.java" in prompt


@pytest.mark.asyncio
async def test_implement_agent_error_carries_tokens_and_cost():
    """Errors raised by the agent must carry tokens and cost_usd for LLM calls already made."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        # Response missing @SpringBootApplication (will trigger ValueError in write_outputs)
        controller_java = """package com.example;

import org.springframework.web.bind.annotation.RestController;

@RestController
public class TestController {}
"""
        bad_output = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )

        llm = FakeClient([bad_output])
        agent = ImplementAgent(llm, skip_build=True)

        ctx = _make_context(workdir, llm, skip_build=True)

        # Run should raise ImplementAgentError with tokens and cost
        with pytest.raises(ImplementAgentError) as exc_info:
            await agent.run(ctx)

        error = exc_info.value
        assert isinstance(error, ImplementAgentError)
        assert error.tokens > 0
        assert error.cost_usd >= 0.0
        assert "@SpringBootApplication" in str(error)


@pytest.mark.asyncio
async def test_implement_agent_policy_error_carries_tokens_and_cost():
    """PolicyError raised during write_outputs should be wrapped with tokens and cost."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        # Response with path traversal (will trigger PolicyError in workspace.write)
        app_java = """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        controller_java = """package com.example;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class TestController {

    @GetMapping("/hello")
    public String hello() {
        return "world";
    }
}
"""
        bad_output = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/Application.java",
                        "content": app_java,
                    },
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                    {"path": "../evil", "content": "malicious"},
                ]
            }
        )

        llm = FakeClient([bad_output])
        agent = ImplementAgent(llm, skip_build=True)

        ctx = _make_context(workdir, llm, skip_build=True)

        # Run should raise ImplementAgentError with tokens and cost
        with pytest.raises(ImplementAgentError) as exc_info:
            await agent.run(ctx)

        error = exc_info.value
        assert isinstance(error, ImplementAgentError)
        assert error.tokens > 0
        assert error.cost_usd >= 0.0
        assert "directory_traversal" in str(error)
        # Check retry feedback stored on agent
        assert "Policy violation" in agent._last_rejection_error
        assert "directory_traversal" in agent._last_rejection_error


@pytest.mark.asyncio
async def test_implement_agent_compile_error_uses_compiler_variant():
    """Compile errors should use the compiler-output variant in retry prompt."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        app_java = """package com.example;

import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {}
"""
        controller_java = """package com.example;

import org.springframework.web.bind.annotation.RestController;

@RestController
public class TestController {}
"""
        bad_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/Application.java", "content": app_java},
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )

        llm = FakeClient([bad_output])
        agent = ImplementAgent(llm, skip_build=False)

        ctx = _make_context(workdir, llm, skip_build=False)

        # Mock compile check to simulate failure
        original_compile_check = ImplementAgent._run_compile_check

        async def mock_compile_check(self, workdir, audit):
            error_msg = (
                "Compilation failed:\n"
                "[ERROR] TestController.java:10: error: missing return statement"
            )
            raise RuntimeError(error_msg) from None

        ImplementAgent._run_compile_check = mock_compile_check

        try:
            with pytest.raises(ImplementAgentError, match="Compilation failed"):
                await agent.run(ctx)

            # Check that compile error was stored
            assert agent._last_rejection_error is not None
            assert "Compilation failed" in agent._last_rejection_error

            # Next prompt should use compiler-output variant
            prompt = agent.build_user_prompt(ctx)
            assert "previous attempt failed to compile" in prompt
            assert "missing return statement" in prompt
            # Should NOT contain the generalized "file paths you returned were" for compile errors
            assert "file paths you returned were" not in prompt

        finally:
            ImplementAgent._run_compile_check = original_compile_check


@pytest.mark.asyncio
async def test_implement_agent_success_clears_rejection_state():
    """On successful run, rejection error and file paths should be cleared."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        app_java = """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        controller_java = """package com.example;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class TestController {

    @GetMapping("/hello")
    public String hello() {
        return "world";
    }
}
"""
        good_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/Application.java", "content": app_java},
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )

        llm = FakeClient([good_output])
        agent = ImplementAgent(llm, skip_build=True)

        ctx = _make_context(workdir, llm, skip_build=True)

        # Manually set rejection state to simulate previous failure
        agent._last_rejection_error = "Some previous error"
        agent._last_file_paths = ["src/main/java/com/example/OldFile.java"]

        result = await agent.run(ctx)

        assert result is not None
        # 2 LLM files + 1 template pom.xml = 3 artifacts
        assert len(result.artifacts) == 3
        # State should be cleared on success
        assert agent._last_rejection_error is None
        assert agent._last_file_paths == []


def test_implement_agent_uses_sonnet_model():
    """ImplementAgent should use claude-sonnet-5-5 model."""
    from orchestrator.agents.implement import ImplementAgent

    assert ImplementAgent.model == "claude-sonnet-5-5"


# ===== Brownfield test check tests =====


@pytest.mark.asyncio
async def test_implement_agent_brownfield_runs_test_check(monkeypatch):
    """In brownfield mode (analysis.json exists), agent should run mvn test instead of compile."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        # Create analysis.json to trigger brownfield mode
        analysis = {"impacted_files": [], "impacted_apis": [], "data_flows": [], "risks": []}
        (workdir / "analysis.json").write_text(json.dumps(analysis))

        app_java = """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        controller_java = """package com.example;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class TestController {

    @GetMapping("/hello")
    public String hello() {
        return "world";
    }
}
"""
        fake_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/Application.java", "content": app_java},
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm, skip_build=False)

        # Mock the test check to verify it's called (not compile check)
        from orchestrator.agents.implement import ImplementAgent

        test_check_called = {"called": False}
        compile_check_called = {"called": False}

        original_test_check = ImplementAgent._run_test_check
        original_compile_check = ImplementAgent._run_compile_check

        async def mock_test_check(self, workdir, audit):
            test_check_called["called"] = True

        async def mock_compile_check(self, workdir, audit):
            compile_check_called["called"] = True

        ImplementAgent._run_test_check = mock_test_check
        ImplementAgent._run_compile_check = mock_compile_check

        try:
            agent = ImplementAgent(llm, skip_build=False)
            result = await agent.run(ctx)

            assert result is not None
            assert test_check_called["called"] is True
            assert compile_check_called["called"] is False
        finally:
            ImplementAgent._run_test_check = original_test_check
            ImplementAgent._run_compile_check = original_compile_check


@pytest.mark.asyncio
async def test_implement_agent_greenfield_runs_compile_check(monkeypatch):
    """In greenfield mode (no analysis.json, no src/main), agent should run mvn compile."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        # No analysis.json and no src/main/java -> greenfield mode

        app_java = """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        controller_java = """package com.example;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class TestController {

    @GetMapping("/hello")
    public String hello() {
        return "world";
    }
}
"""
        fake_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/Application.java", "content": app_java},
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm, skip_build=False)

        # Mock the checks to verify which one is called
        from orchestrator.agents.implement import ImplementAgent

        test_check_called = {"called": False}
        compile_check_called = {"called": False}

        original_test_check = ImplementAgent._run_test_check
        original_compile_check = ImplementAgent._run_compile_check

        async def mock_test_check(self, workdir, audit):
            test_check_called["called"] = True

        async def mock_compile_check(self, workdir, audit):
            compile_check_called["called"] = True

        ImplementAgent._run_test_check = mock_test_check
        ImplementAgent._run_compile_check = mock_compile_check

        try:
            agent = ImplementAgent(llm, skip_build=False)
            result = await agent.run(ctx)

            assert result is not None
            assert test_check_called["called"] is False
            assert compile_check_called["called"] is True
        finally:
            ImplementAgent._run_test_check = original_test_check
            ImplementAgent._run_compile_check = original_compile_check


@pytest.mark.asyncio
async def test_implement_agent_brownfield_test_failure_then_retry_succeeds(monkeypatch):
    """Brownfield test failure then retry succeeds with test name in prompt."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        # Create analysis.json to trigger brownfield mode
        analysis = {"impacted_files": [], "impacted_apis": [], "data_flows": [], "risks": []}
        (workdir / "analysis.json").write_text(json.dumps(analysis))

        # First response: valid code
        app_java = """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        controller_java = """package com.example;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class TestController {

    @GetMapping("/hello")
    public String hello() {
        return "world";
    }
}
"""
        bad_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/Application.java", "content": app_java},
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )

        # Second response: corrected code (same but simulating fix)
        good_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/Application.java", "content": app_java},
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )

        # FakeClient returns bad first, then good
        llm = FakeClient([bad_output, good_output])

        # Mock test check to simulate failure then success
        from orchestrator.agents.implement import ImplementAgent

        call_count = {"count": 0}

        original_test_check = ImplementAgent._run_test_check

        async def mock_test_check(self, workdir, audit):
            call_count["count"] += 1
            if call_count["count"] == 1:
                # First call: simulate test failure with surefire output
                error_msg = (
                    "Tests failed:\n"
                    "LinkControllerTest.testShorten()  FAILED\n"
                    "  AssertionError: Expected 201 but got 400\n"
                    "LinkControllerTest.testRedirect()  FAILED\n"
                    "  AssertionError: Expected 302 but got 404\n"
                    "Tests run: 2, Failures: 2, Errors: 0, Skipped: 0\n"
                    "<<< FAILURE! - in LinkControllerTest\n"
                )
                raise RuntimeError(error_msg) from None
            # Second call: success (no exception)

        ImplementAgent._run_test_check = mock_test_check

        try:
            ctx = _make_context(workdir, llm, skip_build=False)
            agent = ImplementAgent(llm, skip_build=False)

            # First attempt - should fail with test error
            with pytest.raises(ImplementAgentError, match="Tests failed"):
                await agent.run(ctx)

            # Check that test error was stored
            assert agent._last_rejection_error is not None
            assert "Tests failed" in agent._last_rejection_error
            assert "LinkControllerTest.testShorten" in agent._last_rejection_error
            assert "AssertionError" in agent._last_rejection_error

            # Next prompt should include test failure message with the specific instruction
            prompt = agent.build_user_prompt(ctx)
            assert "Your change broke existing tests:" in prompt
            assert "LinkControllerTest.testShorten" in prompt
            assert "Fix the main code. Do not edit or delete existing tests" in prompt
            assert "unless the requirement explicitly changes that behavior" in prompt

            # Now run with good output (simulating retry with corrected code)
            llm2 = FakeClient([good_output])
            agent2 = ImplementAgent(llm2, skip_build=False)
            agent2._last_rejection_error = agent._last_rejection_error

            ctx2 = _make_context(workdir, llm2, skip_build=False)
            result = await agent2.run(ctx2)

            assert result is not None
            # 2 LLM files + 1 template pom.xml = 3 artifacts
            assert len(result.artifacts) == 3

        finally:
            ImplementAgent._run_test_check = original_test_check


@pytest.mark.asyncio
async def test_implement_agent_brownfield_mvn_missing_skips_test_check(monkeypatch):
    """Mvn missing in brownfield mode skips test check, recorded in audit."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        # Create analysis.json to trigger brownfield mode
        analysis = {"impacted_files": [], "impacted_apis": [], "data_flows": [], "risks": []}
        (workdir / "analysis.json").write_text(json.dumps(analysis))

        # Hide mvn from PATH
        monkeypatch.delenv("PATH", raising=False)
        monkeypatch.setenv("PATH", "/usr/bin:/bin")  # Minimal PATH without mvn

        app_java = """package com.example;

import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {}
"""
        controller_java = """package com.example;

import org.springframework.web.bind.annotation.RestController;

@RestController
public class TestController {}
"""
        fake_output = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/Application.java",
                        "content": app_java,
                    },
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm, skip_build=False)
        result = await run_implement_agent(ctx)

        assert result is not None
        # 2 LLM files + 1 template pom.xml = 3 artifacts
        assert len(result.artifacts) == 3

        # Check audit has test_skipped record
        audit_content = (workdir / "audit.jsonl").read_text()
        assert "test_skipped: mvn not installed" in audit_content


@pytest.mark.asyncio
async def test_implement_agent_brownfield_skip_build_skips_test_check():
    """When skip_build=True in brownfield mode, test check should be skipped."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        # Create analysis.json to trigger brownfield mode
        analysis = {"impacted_files": [], "impacted_apis": [], "data_flows": [], "risks": []}
        (workdir / "analysis.json").write_text(json.dumps(analysis))

        app_java = """package com.example;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication.run(Application.class, args);
    }
}
"""
        controller_java = """package com.example;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class TestController {

    @GetMapping("/hello")
    public String hello() {
        return "world";
    }
}
"""
        fake_output = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/Application.java",
                        "content": app_java,
                    },
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )
        llm = FakeClient([fake_output])

        # Create context with skip_build=True
        ctx = _make_context(workdir, llm, skip_build=True)
        result = await run_implement_agent(ctx)

        assert result is not None
        # 2 LLM files + 1 template pom.xml = 3 artifacts
        assert len(result.artifacts) == 3
