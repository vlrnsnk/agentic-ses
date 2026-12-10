"""Tests for the codebase analysis agent."""

import json
import tempfile
from pathlib import Path

import pytest

from orchestrator.agents.analysis import AnalysisAgent, AnalysisOutput, run_analysis_agent
from orchestrator.audit import AuditLog
from orchestrator.context import RunContext
from orchestrator.llm.fake import FakeClient
from orchestrator.models import NodeSpec
from orchestrator.state import RunState as RunStateModel
from orchestrator.workspace import Workspace


def _make_context(workdir: Path, llm: FakeClient, node_id: str = "analysis") -> RunContext:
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


def _write_baseline(workdir: Path):
    """Write a sample baseline Spring Boot project."""
    # pom.xml
    pom = """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
    <modelVersion>4.0.0</modelVersion>
    <groupId>com.example</groupId>
    <artifactId>url-shortener</artifactId>
    <version>1.0.0</version>
    <parent>
        <groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-parent</artifactId>
        <version>3.2.0</version>
    </parent>
    <dependencies>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-web</artifactId>
        </dependency>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-data-jpa</artifactId>
        </dependency>
        <dependency>
            <groupId>com.h2database</groupId>
            <artifactId>h2</artifactId>
            <scope>runtime</scope>
        </dependency>
    </dependencies>
</project>
"""
    (workdir / "pom.xml").write_text(pom)

    # Application main class
    main_java = """package com.example.urlshortener;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class UrlShortenerApplication {
    public static void main(String[] args) {
        SpringApplication.run(UrlShortenerApplication.class, args);
    }
}
"""
    app_path = (
        workdir
        / "src"
        / "main"
        / "java"
        / "com"
        / "example"
        / "urlshortener"
        / "UrlShortenerApplication.java"
    )
    app_path.parent.mkdir(parents=True, exist_ok=True)
    app_path.write_text(main_java)

    # Link model
    link_model = """package com.example.urlshortener.model;

import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.time.Instant;

@Entity
@Table(name = "links")
public class Link {
    @Id
    private String code;
    private String targetUrl;
    private long clicks;
    private Instant createdAt;

    // Getters and setters
    public String getCode() { return code; }
    public void setCode(String code) { this.code = code; }
    public String getTargetUrl() { return targetUrl; }
    public void setTargetUrl(String targetUrl) { this.targetUrl = targetUrl; }
    public long getClicks() { return clicks; }
    public void setClicks(long clicks) { this.clicks = clicks; }
    public Instant getCreatedAt() { return createdAt; }
    public void setCreatedAt(Instant createdAt) { this.createdAt = createdAt; }
}
"""
    link_path = (
        workdir
        / "src"
        / "main"
        / "java"
        / "com"
        / "example"
        / "urlshortener"
        / "model"
        / "Link.java"
    )
    link_path.parent.mkdir(parents=True, exist_ok=True)
    link_path.write_text(link_model)

    # LinkRepository
    repository = """package com.example.urlshortener.repository;

import com.example.urlshortener.model.Link;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

@Repository
public interface LinkRepository extends JpaRepository<Link, String> {
}
"""
    repo_path = (
        workdir
        / "src"
        / "main"
        / "java"
        / "com"
        / "example"
        / "urlshortener"
        / "repository"
        / "LinkRepository.java"
    )
    repo_path.parent.mkdir(parents=True, exist_ok=True)
    repo_path.write_text(repository)

    # LinkService
    service = """package com.example.urlshortener.service;

import com.example.urlshortener.model.Link;
import com.example.urlshortener.repository.LinkRepository;
import org.springframework.stereotype.Service;
import java.util.Optional;
import java.util.Random;

@Service
public class LinkService {
    private final LinkRepository repository;
    private final Random random = new Random();

    public LinkService(LinkRepository repository) {
        this.repository = repository;
    }

    public Link create(String targetUrl) {
        String code = generateCode();
        Link link = new Link();
        link.setCode(code);
        link.setTargetUrl(targetUrl);
        link.setClicks(0);
        link.setCreatedAt(java.time.Instant.now());
        return repository.save(link);
    }

    public Optional<Link> findByCode(String code) {
        return repository.findById(code);
    }

    public void incrementClicks(String code) {
        repository.findById(code).ifPresent(link -> {
            link.setClicks(link.getClicks() + 1);
            repository.save(link);
        });
    }

    private String generateCode() {
        String chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
        StringBuilder sb = new StringBuilder(6);
        for (int i = 0; i < 6; i++) {
            sb.append(chars.charAt(random.nextInt(chars.length())));
        }
        return sb.toString();
    }
}
"""
    service_path = (
        workdir
        / "src"
        / "main"
        / "java"
        / "com"
        / "example"
        / "urlshortener"
        / "service"
        / "LinkService.java"
    )
    service_path.parent.mkdir(parents=True, exist_ok=True)
    service_path.write_text(service)

    # LinkController
    controller = """package com.example.urlshortener.controller;

import com.example.urlshortener.model.Link;
import com.example.urlshortener.service.LinkService;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import java.net.URI;
import java.util.Optional;

@RestController
@RequestMapping("/")
public class LinkController {
    private final LinkService service;

    public LinkController(LinkService service) {
        this.service = service;
    }

    @PostMapping("/shorten")
    public ResponseEntity<Link> shorten(@RequestBody String targetUrl) {
        Link link = service.create(targetUrl);
        return ResponseEntity.created(URI.create("/" + link.getCode())).body(link);
    }

    @GetMapping("/{code}")
    public ResponseEntity<Void> redirect(@PathVariable String code) {
        Optional<Link> link = service.findByCode(code);
        if (link.isEmpty()) {
            return ResponseEntity.notFound().build();
        }
        service.incrementClicks(code);
        return ResponseEntity.status(302).location(URI.create(link.get().getTargetUrl())).build();
    }

    @GetMapping("/stats/{code}")
    public ResponseEntity<Link> stats(@PathVariable String code) {
        Optional<Link> link = service.findByCode(code);
        if (link.isEmpty()) {
            return ResponseEntity.notFound().build();
        }
        return ResponseEntity.ok(link.get());
    }
}
"""
    ctrl_path = (
        workdir
        / "src"
        / "main"
        / "java"
        / "com"
        / "example"
        / "urlshortener"
        / "controller"
        / "LinkController.java"
    )
    ctrl_path.parent.mkdir(parents=True, exist_ok=True)
    ctrl_path.write_text(controller)

    # application.properties
    props = """spring.datasource.url=jdbc:h2:mem:testdb
spring.datasource.driver-class-name=org.h2.Driver
spring.jpa.database-platform=org.hibernate.dialect.H2Dialect
spring.h2.console.enabled=true
"""
    props_path = workdir / "src" / "main" / "resources" / "application.properties"
    props_path.parent.mkdir(parents=True, exist_ok=True)
    props_path.write_text(props)

    # OpenAPI spec
    openapi = """openapi: 3.1.0
info:
  title: URL Shortener API
  version: 1.0.0
paths:
  /shorten:
    post:
      summary: Create a short link
      requestBody:
        required: true
        content:
          text/plain:
            schema:
              type: string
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
    (workdir / "design" / "openapi.yaml").parent.mkdir(parents=True, exist_ok=True)
    (workdir / "design" / "openapi.yaml").write_text(openapi)


class TestAnalysisAgent:
    """Tests for the analysis agent."""

    @pytest.mark.asyncio
    async def test_analysis_agent_scans_baseline(self):
        """Analysis agent should scan baseline directory and produce analysis.json."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)
            _write_baseline(workdir)

            # Create requirement.md
            (workdir / "requirement.md").write_text(
                "Add link expiry and per-IP rate limiting to the URL shortener."
            )

            # Fake LLM response
            fake_output = json.dumps(
                {
                    "impacted_files": [
                        "src/main/java/com/example/urlshortener/model/Link.java",
                        "src/main/java/com/example/urlshortener/service/LinkService.java",
                        "src/main/java/com/example/urlshortener/controller/LinkController.java",
                        "src/main/resources/application.properties",
                    ],
                    "new_files": [
                        "src/main/java/com/example/urlshortener/model/ExpiryPolicy.java",
                        "src/main/java/com/example/urlshortener/service/RateLimiter.java",
                    ],
                    "impacted_apis": [
                        "POST /shorten",
                        "GET /{code}",
                        "GET /stats/{code}",
                    ],
                    "data_flows": [
                        (
                            "POST /shorten -> LinkController.shorten() -> "
                            "LinkService.create() -> LinkRepository.save() -> DB"
                        ),
                        (
                            "GET /{code} -> LinkController.redirect() -> "
                            "LinkService.findByCode() -> LinkRepository.findById() "
                            "-> DB -> redirect"
                        ),
                        (
                            "GET /stats/{code} -> LinkController.stats() -> "
                            "LinkService.findByCode() -> LinkRepository.findById() -> DB"
                        ),
                    ],
                    "risks": [
                        "Adding expiry requires DB migration for existing links",
                        "Rate limiting needs distributed state if scaled horizontally",
                        "Expiry check on redirect adds latency",
                    ],
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "analysis")
            result = await run_analysis_agent(ctx)

            assert result is not None
            assert len(result.artifacts) == 1
            assert result.artifacts[0].path == "analysis.json"

            # Verify analysis.json was created
            analysis_path = workdir / "analysis.json"
            assert analysis_path.exists()

            analysis_data = json.loads(analysis_path.read_text())
            assert "impacted_files" in analysis_data
            assert "impacted_apis" in analysis_data
            assert "data_flows" in analysis_data
            assert "risks" in analysis_data

            # Check specific impacts
            link_file = "src/main/java/com/example/urlshortener/model/Link.java"
            assert link_file in analysis_data["impacted_files"]
            assert "POST /shorten" in analysis_data["impacted_apis"]

    @pytest.mark.asyncio
    async def test_analysis_agent_handles_missing_baseline(self):
        """Analysis agent should raise FileNotFoundError if baseline missing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)

            (workdir / "requirement.md").write_text("Add feature X")

            empty_output = json.dumps(
                {
                    "impacted_files": [],
                    "new_files": [],
                    "impacted_apis": [],
                    "data_flows": [],
                    "risks": [],
                }
            )
            llm = FakeClient([empty_output])

            ctx = _make_context(workdir, llm, "analysis")
            agent = AnalysisAgent(llm)

            # build_user_prompt should raise FileNotFoundError
            with pytest.raises(FileNotFoundError):
                agent.build_user_prompt(ctx)

    @pytest.mark.asyncio
    async def test_analysis_agent_baseline_in_workdir_directly(self):
        """Analysis agent should find baseline if files are directly in workdir."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)

            # Create baseline directly in workdir (no baseline/ subdirectory)
            app_path = workdir / "src" / "main" / "java" / "com" / "example" / "App.java"
            app_path.parent.mkdir(parents=True, exist_ok=True)
            app_path.write_text("public class App {}")

            (workdir / "requirement.md").write_text("Add feature X")

            fake_output = json.dumps(
                {
                    "impacted_files": ["src/main/java/com/example/App.java"],
                    "new_files": [],
                    "impacted_apis": [],
                    "data_flows": [],
                    "risks": [],
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "analysis")
            result = await run_analysis_agent(ctx)

            assert result is not None
            assert len(result.artifacts) == 1

    @pytest.mark.asyncio
    async def test_analysis_agent_limits_files_to_40(self):
        """Analysis agent should cap file scan at 40 files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)

            # Create baseline structure with src directory so workdir is used as baseline
            (workdir / "src").mkdir(parents=True, exist_ok=True)

            # Create 50 small files under src
            for i in range(50):
                (workdir / "src" / f"file{i}.txt").write_text(f"Content {i}")

            (workdir / "requirement.md").write_text("Analyze this")

            # Capture the prompt to verify file limit
            empty_output = json.dumps(
                {
                    "impacted_files": [],
                    "new_files": [],
                    "impacted_apis": [],
                    "data_flows": [],
                    "risks": [],
                }
            )
            llm = FakeClient([empty_output])
            ctx = _make_context(workdir, llm, "analysis")
            agent = AnalysisAgent(llm)

            user_prompt = agent.build_user_prompt(ctx)

            # Should mention file limit in the header
            assert "max 40 files" in user_prompt

    @pytest.mark.asyncio
    async def test_analysis_agent_skips_binary_files(self):
        """Analysis agent should skip binary files gracefully."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)

            app_path = workdir / "src" / "main" / "java" / "App.java"
            app_path.parent.mkdir(parents=True, exist_ok=True)
            app_path.write_text("public class App {}")

            # Binary file (invalid UTF-8)
            (workdir / "data.bin").write_bytes(b"\xff\xfe\x00\x01")

            (workdir / "requirement.md").write_text("Analyze")

            fake_output = json.dumps(
                {
                    "impacted_files": [],
                    "new_files": [],
                    "impacted_apis": [],
                    "data_flows": [],
                    "risks": [],
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "analysis")
            agent = AnalysisAgent(llm)

            user_prompt = agent.build_user_prompt(ctx)

            # Binary file should show as <binary file>
            assert "<binary file>" in user_prompt

    @pytest.mark.asyncio
    async def test_analysis_agent_truncates_large_files(self):
        """Analysis agent should truncate files at 2KB."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)

            # Create baseline structure with src directory so workdir is used as baseline
            (workdir / "src").mkdir(parents=True, exist_ok=True)

            # Create a file larger than 2KB under src
            large_content = "x" * 3000
            (workdir / "src" / "large.txt").write_text(large_content)

            (workdir / "requirement.md").write_text("Analyze")

            fake_output = json.dumps(
                {
                    "impacted_files": [],
                    "new_files": [],
                    "impacted_apis": [],
                    "data_flows": [],
                    "risks": [],
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "analysis")
            agent = AnalysisAgent(llm)

            user_prompt = agent.build_user_prompt(ctx)

            # Should be truncated
            assert "(truncated)" in user_prompt


class TestAnalysisOutputModel:
    """Tests for the AnalysisOutput model."""

    def test_analysis_output_validation(self):
        """AnalysisOutput model should validate correctly."""
        data = {
            "impacted_files": ["file1.java", "file2.java"],
            "new_files": ["new_file.java"],
            "impacted_apis": ["GET /api"],
            "data_flows": ["flow1"],
            "risks": ["risk1"],
        }
        output = AnalysisOutput(**data)
        assert len(output.impacted_files) == 2
        assert len(output.new_files) == 1
        assert len(output.impacted_apis) == 1
        assert len(output.data_flows) == 1
        assert len(output.risks) == 1

    def test_analysis_output_empty_defaults(self):
        """AnalysisOutput defaults to empty lists."""
        output = AnalysisOutput()
        assert output.impacted_files == []
        assert output.new_files == []
        assert output.impacted_apis == []
        assert output.data_flows == []
        assert output.risks == []


class TestAnalysisAgentFactory:
    """Tests for AnalysisAgent configuration."""

    def test_analysis_agent_name_and_config(self):
        """AnalysisAgent should have correct name and config."""
        agent = AnalysisAgent()
        assert agent.name == "analysis"
        assert agent.prompt_file == "analysis.v1.md"
        assert agent.output_model == AnalysisOutput
        assert agent.model == "claude-haiku-5-5"
