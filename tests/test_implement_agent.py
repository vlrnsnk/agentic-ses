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


# ===== Compile check tests =====


@pytest.mark.asyncio
async def test_implement_agent_skip_build_skips_compile_check():
    """When skip_build=True, compile check should be skipped."""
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
        fake_output = json.dumps(
            {
                "files": [
                    {
                        "path": "src/main/java/com/example/pom.xml",
                        "content": pom_xml,
                    },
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

        pom_xml = """<?xml version="1.0" encoding="UTF-8"?>
<project>
    <modelVersion>4.0.0</modelVersion>
    <groupId>com.example</groupId>
    <artifactId>test-app</artifactId>
    <version>1.0.0</version>
</project>
"""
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
                        "path": "src/main/java/com/example/pom.xml",
                        "content": pom_xml,
                    },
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
        pom_xml = """<?xml version="1.0" encoding="UTF-8"?>
<project>
    <modelVersion>4.0.0</modelVersion>
    <groupId>com.example</groupId>
    <artifactId>test-app</artifactId>
    <version>1.0.0</version>
</project>
"""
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
                        "path": "src/main/java/com/example/pom.xml",
                        "content": pom_xml,
                    },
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
                        "path": "src/main/java/com/example/pom.xml",
                        "content": pom_xml,
                    },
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
                self._last_compile_error = (
                    "[ERROR] TestController.java:10: error: missing return statement\n"
                    "[ERROR] 1 error"
                )
                raise RuntimeError(f"Compilation failed:\n{self._last_compile_error}") from None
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
            try:
                await agent.run(ctx)
            except RuntimeError as e:
                assert "Compilation failed" in str(e)
                assert "missing return statement" in str(e)
            else:
                raise AssertionError("Expected compile failure")

            # Check that error was stored
            assert agent._last_compile_error is not None
            assert "missing return statement" in agent._last_compile_error

            # Second attempt - build prompt should include the error
            prompt = agent.build_user_prompt(ctx)
            assert "previous attempt failed to compile" in prompt
            assert "missing return statement" in prompt

            # Now run with good output (simulating retry with corrected code)
            # We need a new agent with the good output
            llm2 = FakeClient([good_output])
            agent2 = ImplementAgent(llm2, skip_build=False)
            # Manually set the last error to simulate retry
            agent2._last_compile_error = agent._last_compile_error

            ctx2 = _make_context(workdir, llm2, skip_build=False)
            result = await agent2.run(ctx2)

            assert result is not None
            assert len(result.artifacts) == 3

        finally:
            # Restore original method
            ImplementAgent._run_compile_check = original_compile_check
