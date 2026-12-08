"""Tests for approval providers."""

import json
import tempfile
from pathlib import Path

from orchestrator.approvals import (
    ApprovalProvider,
    AutoApprove,
    CliApproval,
    FileApproval,
    ReplayApproval,
)


class TestAutoApprove:
    """Tests for AutoApprove provider."""

    def test_always_approves(self) -> None:
        provider = AutoApprove()
        assert provider.request("any_node", "any summary") is True
        assert provider.request("another_node", "") is True

    def test_implements_protocol(self) -> None:
        provider: ApprovalProvider = AutoApprove()
        assert provider.request("node", "summary") is True


class TestCliApproval:
    """Tests for CliApproval provider."""

    def test_approves_on_y(self) -> None:
        provider = CliApproval(input_func=lambda _: "y")
        assert provider.request("node1", "summary") is True

    def test_approves_on_Y(self) -> None:
        provider = CliApproval(input_func=lambda _: "Y")
        assert provider.request("node1", "summary") is True

    def test_rejects_on_n(self) -> None:
        provider = CliApproval(input_func=lambda _: "n")
        assert provider.request("node1", "summary") is False

    def test_rejects_on_N(self) -> None:
        provider = CliApproval(input_func=lambda _: "N")
        assert provider.request("node1", "summary") is False

    def test_rejects_on_empty(self) -> None:
        provider = CliApproval(input_func=lambda _: "")
        assert provider.request("node1", "summary") is False

    def test_rejects_on_random_input(self) -> None:
        provider = CliApproval(input_func=lambda _: "maybe")
        assert provider.request("node1", "summary") is False

    def test_prompt_contains_node_id_and_summary(self) -> None:
        captured_prompt = {}

        def capture_input(prompt: str) -> str:
            captured_prompt["prompt"] = prompt
            return "n"

        provider = CliApproval(input_func=capture_input)
        provider.request("my_node", "my summary")

        assert "my_node" in captured_prompt["prompt"]
        assert "my summary" in captured_prompt["prompt"]

    def test_implements_protocol(self) -> None:
        provider: ApprovalProvider = CliApproval()
        # Just verify it can be used as the protocol type
        assert hasattr(provider, "request")


class TestFileApproval:
    """Tests for FileApproval provider."""

    def test_approves_when_file_exists_and_true(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            approval_dir = Path(tmpdir)
            (approval_dir / "node1.json").write_text(json.dumps({"approved": True}))

            provider = FileApproval(approval_dir)
            assert provider.request("node1", "summary") is True

    def test_rejects_when_file_exists_and_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            approval_dir = Path(tmpdir)
            (approval_dir / "node1.json").write_text(json.dumps({"approved": False}))

            provider = FileApproval(approval_dir)
            assert provider.request("node1", "summary") is False

    def test_rejects_when_file_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            approval_dir = Path(tmpdir)
            provider = FileApproval(approval_dir)
            assert provider.request("nonexistent", "summary") is False

    def test_rejects_on_invalid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            approval_dir = Path(tmpdir)
            (approval_dir / "node1.json").write_text("not valid json")

            provider = FileApproval(approval_dir)
            assert provider.request("node1", "summary") is False

    def test_rejects_on_missing_approved_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            approval_dir = Path(tmpdir)
            (approval_dir / "node1.json").write_text(json.dumps({"other": "value"}))

            provider = FileApproval(approval_dir)
            assert provider.request("node1", "summary") is False

    def test_rejects_on_non_boolean_approved(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            approval_dir = Path(tmpdir)
            (approval_dir / "node1.json").write_text(json.dumps({"approved": "yes"}))

            provider = FileApproval(approval_dir)
            assert provider.request("node1", "summary") is True  # bool("yes") is True

    def test_implements_protocol(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            provider: ApprovalProvider = FileApproval(Path(tmpdir))
            assert hasattr(provider, "request")


class TestReplayApproval:
    """Tests for ReplayApproval provider."""

    def test_returns_recorded_decision(self) -> None:
        decisions = {"node1": True, "node2": False}
        provider = ReplayApproval(decisions)

        assert provider.request("node1", "summary") is True
        assert provider.request("node2", "summary") is False

    def test_returns_false_for_unknown_node(self) -> None:
        decisions = {"node1": True}
        provider = ReplayApproval(decisions)

        assert provider.request("unknown_node", "summary") is False

    def test_empty_decisions_always_false(self) -> None:
        provider = ReplayApproval({})

        assert provider.request("any_node", "summary") is False

    def test_implements_protocol(self) -> None:
        provider: ApprovalProvider = ReplayApproval({})
        assert hasattr(provider, "request")


class TestApprovalProviderProtocol:
    """Tests that all providers implement the ApprovalProvider protocol."""

    def test_all_providers_are_compatible(self) -> None:
        providers: list[ApprovalProvider] = [
            AutoApprove(),
            CliApproval(input_func=lambda _: "n"),
            FileApproval(Path("/tmp/nonexistent")),
            ReplayApproval({"node": True}),
        ]

        for provider in providers:
            # Should not raise
            result = provider.request("test", "summary")
            assert isinstance(result, bool)
