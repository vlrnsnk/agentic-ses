"""Tests for core models and hashing utilities."""

import tempfile
from pathlib import Path

from orchestrator.hashing import sha256_file, sha256_text
from orchestrator.models import (
    Artifact,
    GateResult,
    NodeResult,
    NodeSpec,
    Status,
)


class TestStatus:
    """Tests for Status enum."""

    def test_status_values(self):
        """Verify all status values are present."""
        assert Status.PENDING == "PENDING"
        assert Status.READY == "READY"
        assert Status.RUNNING == "RUNNING"
        assert Status.AWAITING_APPROVAL == "AWAITING_APPROVAL"
        assert Status.DONE == "DONE"
        assert Status.FAILED == "FAILED"
        assert Status.STALE == "STALE"


class TestNodeSpec:
    """Tests for NodeSpec model."""

    def test_defaults(self):
        """Test NodeSpec default values."""
        spec = NodeSpec(id="test")
        assert spec.id == "test"
        assert spec.depends_on == []
        assert spec.max_retries == 2
        assert spec.requires_approval is False
        assert spec.mutates is False
        assert spec.entry_gates == []
        assert spec.exit_gates == []

    def test_custom_values(self):
        """Test NodeSpec with custom values."""
        spec = NodeSpec(
            id="custom",
            depends_on=["a", "b"],
            max_retries=3,
            requires_approval=True,
            mutates=True,
            entry_gates=["gate1:arg"],
            exit_gates=["gate2:arg"],
        )
        assert spec.depends_on == ["a", "b"]
        assert spec.max_retries == 3
        assert spec.requires_approval is True
        assert spec.mutates is True
        assert spec.entry_gates == ["gate1:arg"]
        assert spec.exit_gates == ["gate2:arg"]


class TestArtifact:
    """Tests for Artifact model."""

    def test_artifact_creation(self):
        """Test Artifact creation and roundtrip."""
        artifact = Artifact(path="output.txt", sha256="abc123", produced_by="node1")
        assert artifact.path == "output.txt"
        assert artifact.sha256 == "abc123"
        assert artifact.produced_by == "node1"

    def test_artifact_json_roundtrip(self):
        """Test Artifact JSON serialization roundtrip."""
        artifact = Artifact(path="output.txt", sha256="abc123", produced_by="node1")
        json_str = artifact.model_dump_json()
        restored = Artifact.model_validate_json(json_str)
        assert restored.path == artifact.path
        assert restored.sha256 == artifact.sha256
        assert restored.produced_by == artifact.produced_by


class TestGateResult:
    """Tests for GateResult model."""

    def test_gate_result_defaults(self):
        """Test GateResult default values."""
        result = GateResult(ok=True)
        assert result.ok is True
        assert result.reason == ""
        assert result.pause is False

    def test_gate_result_with_reason_and_pause(self):
        """Test GateResult with reason and pause."""
        result = GateResult(ok=False, reason="gate failed", pause=True)
        assert result.ok is False
        assert result.reason == "gate failed"
        assert result.pause is True


class TestNodeResult:
    """Tests for NodeResult model."""

    def test_node_result_defaults(self):
        """Test NodeResult default values."""
        result = NodeResult()
        assert result.artifacts == []
        assert result.tokens == 0
        assert result.cost_usd == 0.0
        assert result.summary == ""

    def test_node_result_with_values(self):
        """Test NodeResult with custom values."""
        artifact = Artifact(path="out.txt", sha256="def456", produced_by="node2")
        result = NodeResult(
            artifacts=[artifact],
            tokens=100,
            cost_usd=0.01,
            summary="completed",
        )
        assert len(result.artifacts) == 1
        assert result.artifacts[0].path == "out.txt"
        assert result.tokens == 100
        assert result.cost_usd == 0.01
        assert result.summary == "completed"


class TestHashing:
    """Tests for hashing utilities."""

    def test_sha256_text_known_digest(self):
        """Test sha256_text with known input."""
        # SHA256 of "a"
        result = sha256_text("a")
        expected = "ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb"
        assert result == expected

    def test_sha256_text_different_inputs(self):
        """Test sha256_text produces different hashes for different inputs."""
        assert sha256_text("a") != sha256_text("b")
        assert sha256_text("hello") != sha256_text("world")

    def test_sha256_file_matches_text(self):
        """Test sha256_file matches sha256_text for same content."""
        with tempfile.NamedTemporaryFile(mode="w", delete=False) as f:
            f.write("test content")
            temp_path = Path(f.name)

        try:
            file_hash = sha256_file(temp_path)
            text_hash = sha256_text("test content")
            assert file_hash == text_hash
        finally:
            temp_path.unlink()

    def test_sha256_file_empty(self):
        """Test sha256_file on empty file."""
        with tempfile.NamedTemporaryFile(mode="w", delete=False) as f:
            temp_path = Path(f.name)

        try:
            file_hash = sha256_file(temp_path)
            text_hash = sha256_text("")
            assert file_hash == text_hash
        finally:
            temp_path.unlink()
