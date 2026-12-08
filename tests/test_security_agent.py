"""Tests for the security review agent."""

import json
import tempfile
from pathlib import Path

import pytest

from orchestrator.agents.security import SecurityAgent, SecurityOutput
from orchestrator.audit import AuditLog
from orchestrator.context import RunContext
from orchestrator.llm.fake import FakeClient
from orchestrator.models import NodeSpec
from orchestrator.state import RunState as RunStateModel
from orchestrator.workspace import Workspace


def _make_context(workdir: Path, llm: FakeClient, node_id: str = "security") -> RunContext:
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


class TestSecurityAgent:
    """Tests for the security agent."""

    @pytest.mark.asyncio
    async def test_security_agent_detects_planted_secret(self):
        """Planted secret should yield a high finding from deterministic scan."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)

            # Create a source file with a secret
            src_dir = workdir / "src" / "main" / "java" / "com" / "example"
            src_dir.mkdir(parents=True, exist_ok=True)

            secret_file = src_dir / "Config.java"
            secret_file.write_text(
                "package com.example;\n\n"
                "public class Config {\n"
                '    String apiKey = "AKIAIOSFODNN7EXAMPLE";\n'
                "}\n"
            )

            # Provide empty LLM response (deterministic finding should still appear)
            fake_output = json.dumps({"findings": []})
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "security")
            agent = SecurityAgent(llm)

            # Build user prompt - this runs deterministic scans
            user_prompt = agent.build_user_prompt(ctx)

            # Verify deterministic finding is in the prompt
            assert "AKIAIOSFODNN7EXAMPLE" in user_prompt or "aws_access_key" in user_prompt
            assert "high" in user_prompt.lower()

            # Run the agent
            result = await agent.run(ctx)

            # Verify findings.json was created
            findings_path = workdir / "findings.json"
            assert findings_path.exists()

            findings_data = json.loads(findings_path.read_text())
            assert "findings" in findings_data
            findings = findings_data["findings"]

            # Should have at least one high severity finding for the AWS key
            high_findings = [f for f in findings if f.get("severity") == "high"]
            assert len(high_findings) >= 1

            # Check it's the AWS key finding
            aws_findings = [f for f in high_findings if f.get("rule") == "aws_access_key"]
            assert len(aws_findings) >= 1

            # Verify result
            assert result is not None
            assert len(result.artifacts) == 1
            assert result.artifacts[0].path == "findings.json"

    @pytest.mark.asyncio
    async def test_security_agent_detects_anthropic_key(self):
        """Anthropic API key should be detected as high severity."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)

            src_dir = workdir / "src" / "main" / "java" / "com" / "example"
            src_dir.mkdir(parents=True, exist_ok=True)

            secret_file = src_dir / "Config.java"
            secret_file.write_text(
                "package com.example;\n\n"
                "public class Config {\n"
                '    String key = "sk-ant-abcdef1234567890";\n'
                "}\n"
            )

            fake_output = json.dumps({"findings": []})
            llm = FakeClient([fake_output])
            ctx = _make_context(workdir, llm, "security")
            agent = SecurityAgent(llm)

            await agent.run(ctx)

            findings_path = workdir / "findings.json"
            findings_data = json.loads(findings_path.read_text())
            findings = findings_data["findings"]

            anthropic_findings = [f for f in findings if f.get("rule") == "anthropic_api_key"]
            assert len(anthropic_findings) >= 1
            assert anthropic_findings[0]["severity"] == "high"

    @pytest.mark.asyncio
    async def test_security_agent_detects_password_assignment(self):
        """Password assignment should be detected as high severity."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)

            src_dir = workdir / "src" / "main" / "java" / "com" / "example"
            src_dir.mkdir(parents=True, exist_ok=True)

            secret_file = src_dir / "Config.java"
            secret_file.write_text(
                "package com.example;\n\n"
                "public class Config {\n"
                '    String password = "secret123";\n'
                "}\n"
            )

            fake_output = json.dumps({"findings": []})
            llm = FakeClient([fake_output])
            ctx = _make_context(workdir, llm, "security")
            agent = SecurityAgent(llm)

            await agent.run(ctx)

            findings_path = workdir / "findings.json"
            findings_data = json.loads(findings_path.read_text())
            findings = findings_data["findings"]

            password_findings = [f for f in findings if f.get("rule") == "password_assignment"]
            assert len(password_findings) >= 1
            assert password_findings[0]["severity"] == "high"

    @pytest.mark.asyncio
    async def test_security_agent_detects_network_usage(self):
        """Network usage imports should be detected as medium severity."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)

            src_dir = workdir / "src" / "main" / "java" / "com" / "example"
            src_dir.mkdir(parents=True, exist_ok=True)

            network_file = src_dir / "NetworkClient.java"
            network_file.write_text(
                "package com.example;\n\n"
                "import java.net.http.HttpClient;\n"
                "import java.net.http.HttpRequest;\n\n"
                "public class NetworkClient {\n"
                "    public void call() {}\n"
                "}\n"
            )

            fake_output = json.dumps({"findings": []})
            llm = FakeClient([fake_output])
            ctx = _make_context(workdir, llm, "security")
            agent = SecurityAgent(llm)

            await agent.run(ctx)

            findings_path = workdir / "findings.json"
            findings_data = json.loads(findings_path.read_text())
            findings = findings_data["findings"]

            network_findings = [f for f in findings if f.get("rule") == "network_usage"]
            assert len(network_findings) >= 1
            assert network_findings[0]["severity"] == "medium"

    @pytest.mark.asyncio
    async def test_security_agent_clean_tree_empty_findings(self):
        """Clean tree plus FakeClient with no findings gives empty list."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)

            src_dir = workdir / "src" / "main" / "java" / "com" / "example"
            src_dir.mkdir(parents=True, exist_ok=True)

            # Clean source file
            clean_file = src_dir / "Service.java"
            clean_file.write_text(
                "package com.example;\n\n"
                "public class Service {\n"
                "    public String process(String input) {\n"
                "        return input.toUpperCase();\n"
                "    }\n"
                "}\n"
            )

            # FakeClient returns empty findings
            fake_output = json.dumps({"findings": []})
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "security")
            agent = SecurityAgent(llm)

            result = await agent.run(ctx)

            findings_path = workdir / "findings.json"
            findings_data = json.loads(findings_path.read_text())
            findings = findings_data["findings"]

            # Should have no findings at all (no deterministic, no LLM)
            assert findings == []

            assert result is not None
            assert len(result.artifacts) == 1
            assert result.artifacts[0].path == "findings.json"

    @pytest.mark.asyncio
    async def test_security_agent_merges_deterministic_and_llm_findings(self):
        """Deterministic and LLM findings should be merged in findings.json."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)

            src_dir = workdir / "src" / "main" / "java" / "com" / "example"
            src_dir.mkdir(parents=True, exist_ok=True)

            # File with a secret (deterministic finding)
            secret_file = src_dir / "Config.java"
            secret_file.write_text(
                "package com.example;\n\n"
                "public class Config {\n"
                '    String apiKey = "AKIAIOSFODNN7EXAMPLE";\n'
                "}\n"
            )

            # Another clean file for LLM to potentially find issues
            clean_file = src_dir / "Service.java"
            clean_file.write_text(
                "package com.example;\n\n"
                "public class Service {\n"
                "    public String process(String input) {\n"
                "        return input.toUpperCase();\n"
                "    }\n"
                "}\n"
            )

            # FakeClient returns an LLM finding
            fake_output = json.dumps(
                {
                    "findings": [
                        {
                            "severity": "medium",
                            "rule": "sql_injection",
                            "detail": (
                                "src/main/java/com/example/Service.java: "
                                "Potential SQL injection via string concatenation"
                            ),
                        }
                    ]
                }
            )
            llm = FakeClient([fake_output])

            ctx = _make_context(workdir, llm, "security")
            agent = SecurityAgent(llm)

            await agent.run(ctx)

            findings_path = workdir / "findings.json"
            findings_data = json.loads(findings_path.read_text())
            findings = findings_data["findings"]

            # Should have both deterministic and LLM findings
            assert len(findings) >= 2

            # Check deterministic finding (AWS key)
            aws_findings = [f for f in findings if f.get("rule") == "aws_access_key"]
            assert len(aws_findings) >= 1
            assert aws_findings[0]["severity"] == "high"

            # Check LLM finding
            sql_findings = [f for f in findings if f.get("rule") == "sql_injection"]
            assert len(sql_findings) >= 1
            assert sql_findings[0]["severity"] == "medium"

    @pytest.mark.asyncio
    async def test_security_agent_no_src_dir(self):
        """Agent should handle missing src directory gracefully."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)

            # No src directory
            llm = FakeClient([json.dumps({"findings": []})])
            ctx = _make_context(workdir, llm, "security")
            agent = SecurityAgent(llm)

            await agent.run(ctx)

            findings_path = workdir / "findings.json"
            findings_data = json.loads(findings_path.read_text())
            findings = findings_data["findings"]

            assert findings == []

    @pytest.mark.asyncio
    async def test_security_agent_binary_file_skipped(self):
        """Binary files should be skipped during scanning."""
        with tempfile.TemporaryDirectory() as tmpdir:
            workdir = Path(tmpdir)

            src_dir = workdir / "src" / "main" / "java" / "com" / "example"
            src_dir.mkdir(parents=True, exist_ok=True)

            # Create a binary file
            binary_file = src_dir / "data.bin"
            binary_file.write_bytes(b"\x00\x01\x02\x03\xff\xfe\xfd")

            llm = FakeClient([json.dumps({"findings": []})])
            ctx = _make_context(workdir, llm, "security")
            agent = SecurityAgent(llm)

            await agent.run(ctx)

            findings_path = workdir / "findings.json"
            findings_data = json.loads(findings_path.read_text())
            findings = findings_data["findings"]

            assert findings == []


class TestSecurityOutputModel:
    """Tests for the SecurityOutput model."""

    def test_security_output_validation(self):
        """SecurityOutput model should validate correctly."""
        data = {
            "findings": [
                {"severity": "high", "rule": "sql_injection", "detail": "test"},
                {"severity": "medium", "rule": "xss", "detail": "test2"},
            ]
        }
        output = SecurityOutput(**data)
        assert len(output.findings) == 2
        assert output.findings[0].severity == "high"
        assert output.findings[1].rule == "xss"

    def test_security_output_empty(self):
        """SecurityOutput defaults to empty list."""
        output = SecurityOutput()
        assert output.findings == []


class TestSecurityAgentFactory:
    """Tests for SecurityAgent configuration."""

    def test_security_agent_name_and_config(self):
        """SecurityAgent should have correct name and config."""
        agent = SecurityAgent()
        assert agent.name == "security"
        assert agent.prompt_file == "security.v1.md"
        assert agent.output_model == SecurityOutput
        assert agent.model == "claude-haiku-5-5"
