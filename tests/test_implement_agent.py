"""Tests for the implement agent."""

import json
import tempfile
from pathlib import Path

import pytest

from orchestrator.agents.implement import ImplementAgent, ImplementOutput, run_implement_agent
from orchestrator.audit import AuditLog
from orchestrator.context import RunContext
from orchestrator.llm.fake import FakeClient
from orchestrator.models import NodeSpec
from orchestrator.state import RunState as RunStateModel
from orchestrator.workspace import PolicyError, Workspace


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
    spec = NodeSpec(id="implement", depends_on=["design"], max_retries=2)

    return RunContext(
        run_id=run_id,
        workdir=workdir,
        state=state,
        spec=spec,
        audit=audit,
        workspace=workspace,
        llm=llm,
    )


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

        # FakeClient returns 3 files (pom.xml, Application, Controller)
        pom_xml = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 http://maven.apache.org/xsd/maven-4.0.0.xsd">
    <modelVersion>4.0.0</modelVersion>
    <groupId>com.example</groupId>
    <artifactId>url-shortener</artifactId>
    <version>1.0.0</version>
    <parent>
        <groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-parent</artifactId>
        <version>3.2.0</version>
    </parent>
    <properties>
        <java.version>17</java.version>
    </properties>
    <dependencies>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-web</artifactId>
        </dependency>
    </dependencies>
</project>
"""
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
                        "path": "src/main/java/com/example/urlshortener/pom.xml",
                        "content": pom_xml,
                    },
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
        assert len(result.artifacts) == 3

        # Verify the files exist
        artifact_paths = {a.path for a in result.artifacts}
        assert "src/main/java/com/example/urlshortener/pom.xml" in artifact_paths
        assert "src/main/java/com/example/urlshortener/Application.java" in artifact_paths
        assert "src/main/java/com/example/urlshortener/LinkController.java" in artifact_paths

        # Verify file contents
        pom_content = (workdir / "src/main/java/com/example/urlshortener/pom.xml").read_text()
        assert "spring-boot-starter-parent" in pom_content
        assert "<java.version>17</java.version>" in pom_content

        app_path = "src/main/java/com/example/urlshortener/Application.java"
        app_content = (workdir / app_path).read_text()
        assert "@SpringBootApplication" in app_content

        controller_path = "src/main/java/com/example/urlshortener/LinkController.java"
        controller_content = (workdir / controller_path).read_text()
        assert "@RestController" in controller_content
        assert "@PostMapping" in controller_content


@pytest.mark.asyncio
async def test_implement_agent_path_traversal_raises():
    """Implement agent should raise PolicyError for path traversal attempt."""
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

        # Run the agent - should raise PolicyError during write_outputs
        with pytest.raises(PolicyError):
            await agent.run(ctx)


@pytest.mark.asyncio
async def test_implement_agent_secret_in_content_raises():
    """Implement agent should raise PolicyError for secret in file content."""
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

        # Run the agent - should raise PolicyError during write_outputs
        with pytest.raises(PolicyError):
            await agent.run(ctx)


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
    """Complete Spring Boot file set with pom.xml, @SpringBootApplication,
    and @RestController should pass."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        pom_xml = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 http://maven.apache.org/xsd/maven-4.0.0.xsd">
    <modelVersion>4.0.0</modelVersion>
    <groupId>com.example</groupId>
    <artifactId>test-app</artifactId>
    <version>1.0.0</version>
    <parent>
        <groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-parent</artifactId>
        <version>3.2.0</version>
    </parent>
    <properties>
        <java.version>17</java.version>
    </properties>
    <dependencies>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-web</artifactId>
        </dependency>
    </dependencies>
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
        props = """server.port=8080
spring.application.name=test-app
"""
        fake_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/pom.xml", "content": pom_xml},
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
        assert len(result.artifacts) == 4


@pytest.mark.asyncio
async def test_implement_agent_missing_pom_raises():
    """Missing pom.xml should raise ValueError."""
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

        with pytest.raises(ValueError, match="pom.xml"):
            await run_implement_agent(ctx)


@pytest.mark.asyncio
async def test_implement_agent_missing_spring_boot_application_raises():
    """Missing @SpringBootApplication class should raise ValueError."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        pom_xml = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 http://maven.apache.org/xsd/maven-4.0.0.xsd">
    <modelVersion>4.0.0</modelVersion>
    <groupId>com.example</groupId>
    <artifactId>test-app</artifactId>
    <version>1.0.0</version>
    <parent>
        <groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-parent</artifactId>
        <version>3.2.0</version>
    </parent>
    <properties>
        <java.version>17</java.version>
    </properties>
    <dependencies>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-web</artifactId>
        </dependency>
    </dependencies>
</project>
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
                    {"path": "src/main/java/com/example/pom.xml", "content": pom_xml},
                    {
                        "path": "src/main/java/com/example/TestController.java",
                        "content": controller_java,
                    },
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)

        with pytest.raises(ValueError, match="@SpringBootApplication"):
            await run_implement_agent(ctx)


@pytest.mark.asyncio
async def test_implement_agent_missing_rest_controller_raises():
    """Missing @RestController class should raise ValueError."""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        _write_design_and_openapi(workdir)

        pom_xml = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 http://maven.apache.org/xsd/maven-4.0.0.xsd">
    <modelVersion>4.0.0</modelVersion>
    <groupId>com.example</groupId>
    <artifactId>test-app</artifactId>
    <version>1.0.0</version>
    <parent>
        <groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-parent</artifactId>
        <version>3.2.0</version>
    </parent>
    <properties>
        <java.version>17</java.version>
    </properties>
    <dependencies>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-web</artifactId>
        </dependency>
    </dependencies>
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
        fake_output = json.dumps(
            {
                "files": [
                    {"path": "src/main/java/com/example/pom.xml", "content": pom_xml},
                    {"path": "src/main/java/com/example/Application.java", "content": app_java},
                ]
            }
        )
        llm = FakeClient([fake_output])

        ctx = _make_context(workdir, llm)

        with pytest.raises(ValueError, match="@RestController"):
            await run_implement_agent(ctx)
